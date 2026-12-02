from typing import List, Dict, Any, Union, Optional
import os

from preference_learning import activities_match, normalize_activity_name, clean_term

# Safe ML import
try:
    from ml_duration_model import predict_duration
    ML_AVAILABLE = True
except Exception:
    ML_AVAILABLE = False


def minutes_to_time(m: int) -> str:
    h = (m // 60) % 24
    min_val = m % 60
    return f"{h:02d}:{min_val:02d}"


def get_attr(obj: Any, attr: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


def safe_predict_duration(
    task_name: str,
    planned_duration: int,
    start_time: int,
    user_id: Optional[int] = None,
    db_session: Optional[Any] = None
) -> int:
    if not ML_AVAILABLE or not os.path.exists("duration_model.pkl"):
        return max(5, int(planned_duration))
    try:
        predicted = predict_duration(
            task_name=task_name,
            planned_duration=planned_duration,
            start_minute=start_time,
            user_id=user_id,
            db_session=db_session
        )
        return max(5, int(predicted))
    except Exception:
        # Fallback for unseen labels, model errors, or missing pickle file
        return max(5, int(planned_duration))


# ---------- Semantic Window Detection ----------
def get_semantic_window(task_name: str) -> Optional[tuple]:
    """
    Returns (meal_key, window_start_minute, window_end_minute) if task has a semantic time window.
    """
    clean = clean_term(task_name).lower()
    words = clean.split()

    # 1. Evening snacks / tea / coffee / evg snacks (17:00 - 19:00 / 5:00 PM - 7:00 PM)
    if any(k in clean for k in ["evg snack", "evg snacks", "evening snack", "evening snacks", "snacks", "snack", "tea", "coffee"]) or \
       (("evg" in words or "evening" in words) and "snack" in clean):
        return ("evening_snacks", 17 * 60, 19 * 60)

    # 2. Dinner / night meal / supper (20:00 - 24:00 / 8:00 PM - 12:00 AM)
    if any(k in clean for k in ["dinner", "supper", "night meal"]):
        return ("dinner", 20 * 60, 24 * 60)

    # 3. Lunch / noon meal (12:30 - 15:00 / 12:30 PM - 3:00 PM)
    if any(k in clean for k in ["lunch", "noon meal", "afternoon meal"]):
        return ("lunch", 12 * 60 + 30, 15 * 60)

    # 4. Breakfast / morning meal (08:00 - 10:30 / 8:00 AM - 10:30 AM)
    if any(k in clean for k in ["breakfast", "brunch"]):
        return ("breakfast", 8 * 60, 10 * 60 + 30)

    # 5. General evening tasks (e.g. 'evg walk', 'evening workout') -> 17:00 - 19:00
    if "evg" in words or "evening" in words:
        return ("evening_event", 17 * 60, 19 * 60)

    # 6. General morning tasks (e.g. 'mrng walk', 'morning workout') -> 06:00 - 10:00
    if "mrng" in words or "morning" in words:
        return ("morning_event", 6 * 60, 10 * 60)

    return None


# ---------- Ordering Policy Constants ----------
STRICT_INPUT_ORDER = "STRICT_INPUT_ORDER"
INTELLIGENT_REORDERING = "INTELLIGENT_REORDERING"
VALID_ORDERING_MODES = {STRICT_INPUT_ORDER, INTELLIGENT_REORDERING}


# ---------- Scheduler ----------
def generate_schedule(
    day_start: int,
    day_end: int,
    tasks: List[Union[Dict, Any]],
    user_id: Optional[int] = None,
    db_session: Optional[Any] = None,
    ordering_mode: str = STRICT_INPUT_ORDER,
) -> Dict[str, Any]:
    """
    Generates a daily schedule using minutes-from-midnight time units.
    day_start: e.g. 540 (09:00)
    day_end: e.g. 1380 (23:00)
    ordering_mode: STRICT_INPUT_ORDER (default) or INTELLIGENT_REORDERING
    """
    mode = ordering_mode.value if hasattr(ordering_mode, "value") else str(ordering_mode)
    if mode not in VALID_ORDERING_MODES:
        raise ValueError(
            f"Invalid ordering_mode '{mode}'. Expected one of {sorted(VALID_ORDERING_MODES)}."
        )

    schedule = []
    warnings = []
    conflicts = []

    current_time = day_start
    day_end_time = day_end

    SHORT_BREAK = 10
    LONG_BREAK = 30

    # ---------- Meal windows (minutes from midnight) ----------
    MEALS = {
        "breakfast": (8 * 60, 10 * 60 + 30),         # 08:00 - 10:30 (8:00 AM - 10:30 AM)
        "lunch": (12 * 60 + 30, 15 * 60),           # 12:30 - 15:00 (12:30 PM - 3:00 PM)
        "evening_snacks": (17 * 60, 19 * 60),       # 17:00 - 19:00 (5:00 PM - 7:00 PM)
        "dinner": (20 * 60, 24 * 60),               # 20:00 - 24:00 (8:00 PM - 12:00 AM)
    }

    # ---------- User Preference Learning Integration ----------
    user_preferences = []
    if user_id is not None and db_session is not None:
        try:
            from models import UserPreference
            user_preferences = db_session.query(UserPreference).filter(UserPreference.user_id == user_id).all()
        except Exception:
            user_preferences = []

    # ---------- Validate fixed tasks overlap ----------
    fixed_tasks = [t for t in tasks if bool(get_attr(t, "is_fixed", False))]
    fixed_tasks.sort(key=lambda x: get_attr(x, "fixed_start", 0) or 0)

    for i in range(1, len(fixed_tasks)):
        prev = fixed_tasks[i - 1]
        curr = fixed_tasks[i]
        prev_end = get_attr(prev, "fixed_end", 0) or 0
        curr_start = get_attr(curr, "fixed_start", 0) or 0
        if curr_start < prev_end:
            raise ValueError(
                f"Fixed tasks overlap: {get_attr(prev, 'task_name')} and {get_attr(curr, 'task_name')}"
            )

    # Assign and retain 0-based input_order metadata for every task
    task_input_orders: Dict[int, int] = {}
    for idx, t in enumerate(tasks):
        raw_order = get_attr(t, "input_order", None)
        task_input_orders[id(t)] = int(raw_order) if raw_order is not None else idx

    remaining_tasks = sorted(tasks, key=lambda t: task_input_orders[id(t)])

    # ---------- Schedule tasks preserving ordering policy ----------
    while remaining_tasks:
        if current_time >= day_end_time:
            for rem in remaining_tasks:
                rem_name = str(get_attr(rem, "task_name", "Task"))
                warnings.append(f"Task '{rem_name}' could not fit before day end limit")
                if mode == STRICT_INPUT_ORDER:
                    conflicts.append(
                        f"Conflict: Task '{rem_name}' could not fit before day end limit ({minutes_to_time(day_end_time)}) while preserving strict input order."
                    )
                else:
                    conflicts.append(
                        f"Conflict: Task '{rem_name}' could not fit before day end limit ({minutes_to_time(day_end_time)})."
                    )
            break

        task = remaining_tasks.pop(0)
        is_fixed = bool(get_attr(task, "is_fixed", False))
        name = str(get_attr(task, "task_name", "Task")).strip()

        if is_fixed:
            fs = get_attr(task, "fixed_start")
            fe = get_attr(task, "fixed_end")
            if fs is None or fe is None:
                continue

            if current_time < fs:
                current_time = fs
            elif current_time > fs:
                warnings.append(f"Fixed task '{name}' overlaps with preceding schedule at {minutes_to_time(fs)}")

            schedule.append({
                "start": fs,
                "end": fe,
                "title": name,
                "category": "fixed_task",
                "input_order": task_input_orders[id(task)],
                "formatted": f"{minutes_to_time(fs)} - {minutes_to_time(fe)} | Task: {name} (Fixed)"
            })
            current_time = max(current_time, fe)
            continue

        # Flexible task
        sem_info = get_semantic_window(name)
        is_meal = (name.lower() in MEALS) or (sem_info is not None and sem_info[0] in ("breakfast", "lunch", "evening_snacks", "dinner"))
        meal_key = sem_info[0] if sem_info else (name.lower() if name.lower() in MEALS else None)

        if sem_info is not None:
            w_start, w_end = sem_info[1], sem_info[2]
            if current_time < w_start:
                if mode == INTELLIGENT_REORDERING:
                    # Lookahead Gap-Filling Engine: promote suitable remaining flexible task into gap
                    gap = w_start - current_time
                    promoted_idx = None
                    for idx, candidate in enumerate(remaining_tasks):
                        if not bool(get_attr(candidate, "is_fixed", False)):
                            c_name = str(get_attr(candidate, "task_name", "Task")).strip()
                            c_sem = get_semantic_window(c_name)
                            c_dur = int(get_attr(candidate, "duration", 30))
                            c_valid_now = (c_sem is None) or (
                                c_sem[1] <= current_time and current_time + c_dur <= c_sem[2]
                            )
                            if c_valid_now and c_dur <= gap:
                                promoted_idx = idx
                                break
                    if promoted_idx is not None:
                        promoted_task = remaining_tasks.pop(promoted_idx)
                        remaining_tasks.insert(0, task)
                        task = promoted_task
                        name = str(get_attr(task, "task_name", "Task")).strip()
                        sem_info = get_semantic_window(name)
                        is_meal = (name.lower() in MEALS) or (sem_info is not None and sem_info[0] in ("breakfast", "lunch", "evening_snacks", "dinner"))
                        meal_key = sem_info[0] if sem_info else (name.lower() if name.lower() in MEALS else None)
                    else:
                        current_time = w_start
                else:
                    # STRICT_INPUT_ORDER: wait until the task's valid semantic window
                    current_time = w_start

        # In INTELLIGENT_REORDERING, check if scheduling this task now would cause an upcoming
        # flexible task with an active semantic window to miss its window deadline.
        if mode == INTELLIGENT_REORDERING:
            est_dur = int(get_attr(task, "duration", 30))
            urgent_idx = None
            for idx, candidate in enumerate(remaining_tasks):
                if bool(get_attr(candidate, "is_fixed", False)):
                    continue
                c_name = str(get_attr(candidate, "task_name", "Task")).strip()
                c_sem = get_semantic_window(c_name)
                if c_sem is None:
                    continue
                cw_start, cw_end = c_sem[1], c_sem[2]
                c_dur = int(get_attr(candidate, "duration", 30))
                cand_start = max(current_time, cw_start)
                if cand_start + c_dur <= cw_end and cand_start + c_dur <= day_end_time:
                    # Would scheduling `task` first push past candidate's deadline?
                    if current_time + est_dur > cw_end - c_dur and (sem_info is None or cw_end < sem_info[2]):
                        urgent_idx = idx
                        break
            if urgent_idx is not None:
                promoted_task = remaining_tasks.pop(urgent_idx)
                remaining_tasks.insert(0, task)
                task = promoted_task
                name = str(get_attr(task, "task_name", "Task")).strip()
                sem_info = get_semantic_window(name)
                is_meal = (name.lower() in MEALS) or (sem_info is not None and sem_info[0] in ("breakfast", "lunch", "evening_snacks", "dinner"))
                meal_key = sem_info[0] if sem_info else (name.lower() if name.lower() in MEALS else None)
                if sem_info is not None and current_time < sem_info[1]:
                    current_time = sem_info[1]

        planned = int(get_attr(task, "duration", 30))

        if is_meal:
            duration = planned
        else:
            duration = safe_predict_duration(
                task_name=name,
                planned_duration=planned,
                start_time=current_time,
                user_id=user_id,
                db_session=db_session
            )

        # Hard semantic time window check (cannot violate semantic window in either mode)
        if sem_info is not None:
            w_start, w_end = sem_info[1], sem_info[2]
            if current_time < w_start:
                current_time = w_start
            if current_time + duration > w_end:
                if mode == STRICT_INPUT_ORDER:
                    conflict_msg = (
                        f"Conflict: Task '{name}' requires semantic window "
                        f"{minutes_to_time(w_start)}-{minutes_to_time(w_end)}, which cannot be satisfied "
                        f"at {minutes_to_time(current_time)} without violating strict input order."
                    )
                else:
                    conflict_msg = (
                        f"Conflict: Task '{name}' requires semantic window "
                        f"{minutes_to_time(w_start)}-{minutes_to_time(w_end)}, which cannot be satisfied "
                        f"at {minutes_to_time(current_time)}."
                    )
                conflicts.append(conflict_msg)
                warnings.append(conflict_msg)
                continue

        # Look ahead for next fixed task among remaining tasks
        next_fixed = None
        for rem in remaining_tasks:
            if bool(get_attr(rem, "is_fixed", False)):
                next_fixed = rem
                break

        if next_fixed is not None:
            nfs = get_attr(next_fixed, "fixed_start")
            nfe = get_attr(next_fixed, "fixed_end")
        else:
            nfs = day_end_time
            nfe = day_end_time

        # Check if flexible task fits before next fixed task
        if current_time + duration > nfs:
            if next_fixed is not None:
                warnings.append(
                    f"Task '{name}' could not fit before fixed task '{get_attr(next_fixed, 'task_name')}' at {minutes_to_time(nfs)}; rescheduling after."
                )
                remaining_tasks.remove(next_fixed)
                if current_time < nfs:
                    current_time = nfs
                schedule.append({
                    "start": nfs,
                    "end": nfe,
                    "title": get_attr(next_fixed, "task_name"),
                    "category": "fixed_task",
                    "input_order": task_input_orders[id(next_fixed)],
                    "formatted": f"{minutes_to_time(nfs)} - {minutes_to_time(nfe)} | Task: {get_attr(next_fixed, 'task_name')} (Fixed)"
                })
                current_time = max(current_time, nfe)
                remaining_tasks.insert(0, task)
                continue
            else:
                warnings.append(f"Task '{name}' could not fit before day end limit")
                conflicts.append(
                    f"Conflict: Task '{name}' ({duration}m) could not fit before day end limit ({minutes_to_time(day_end_time)})."
                )
                continue

        if current_time + duration > day_end_time:
            warnings.append(f"Task '{name}' could not fit before day end limit")
            conflicts.append(
                f"Conflict: Task '{name}' ({duration}m) could not fit before day end limit ({minutes_to_time(day_end_time)})."
            )
            continue

        start = current_time
        end = start + duration
        title = name.capitalize() if is_meal else name
        cat = "meal" if is_meal else "task"

        schedule.append({
            "start": start,
            "end": end,
            "title": title,
            "category": cat,
            "input_order": task_input_orders[id(task)],
            "formatted": f"{minutes_to_time(start)} - {minutes_to_time(end)} | Task: {title}"
        })
        current_time = end

        # Preference management
        matching_prefs = [p for p in user_preferences if activities_match(name, getattr(p, "target_activity", ""))]
        skip_break = False
        force_break = False

        for p in matching_prefs:
            ptype = getattr(p, "preference_type", "")
            pref_act = getattr(p, "preferred_activity", "")

            if ptype == "AVOID_BREAK_AFTER":
                skip_break = True
            elif ptype == "PREFER_BREAK_AFTER":
                force_break = True
            elif ptype in ("REPLACE_BREAK_WITH_TASK", "ORDER_AFTER") and pref_act:
                cand_idx = None
                for idx, rem in enumerate(remaining_tasks):
                    rem_name = str(get_attr(rem, "task_name", "")).strip()
                    if activities_match(rem_name, pref_act):
                        cand_idx = idx
                        break
                if cand_idx is not None:
                    cand_task = remaining_tasks[cand_idx]
                    cand_is_fixed = bool(get_attr(cand_task, "is_fixed", False))
                    if not cand_is_fixed:
                        cand_name = str(get_attr(cand_task, "task_name", "")).strip()
                        cand_sem = get_semantic_window(cand_name)
                        cand_is_meal = (cand_name.lower() in MEALS) or (cand_sem is not None and cand_sem[0] in ("breakfast", "lunch", "evening_snacks", "dinner"))
                        cand_planned = int(get_attr(cand_task, "duration", 30))
                        cand_dur = cand_planned if cand_is_meal else safe_predict_duration(
                            task_name=cand_name,
                            planned_duration=cand_planned,
                            start_time=current_time,
                            user_id=user_id,
                            db_session=db_session
                        )
                        fits_space = (current_time + cand_dur <= nfs) and (current_time + cand_dur <= day_end_time)
                        meal_feasible = True
                        if cand_is_meal:
                            w_s, w_e = (cand_sem[1], cand_sem[2]) if cand_sem else MEALS.get(cand_name.lower(), (0, day_end_time))
                            meal_feasible = (current_time >= w_s - 30) and (current_time <= w_e + 30)

                        if fits_space and meal_feasible:
                            if mode == INTELLIGENT_REORDERING:
                                task_to_promote = remaining_tasks.pop(cand_idx)
                                remaining_tasks.insert(0, task_to_promote)
                                if ptype == "REPLACE_BREAK_WITH_TASK":
                                    skip_break = True
                            elif cand_idx == 0 and ptype == "REPLACE_BREAK_WITH_TASK":
                                # In STRICT_INPUT_ORDER, only honor break skipping if candidate is already next in order
                                skip_break = True

        # Adaptive breaks
        if remaining_tasks:
            next_t = remaining_tasks[0]
            next_is_fixed = bool(get_attr(next_t, "is_fixed", False))
            def_break = LONG_BREAK if is_meal else SHORT_BREAK

            if next_is_fixed:
                next_fs = get_attr(next_t, "fixed_start")
                space = (next_fs - current_time) if next_fs is not None else (day_end_time - current_time)
                if skip_break or space < 5:
                    actual_break = 0
                else:
                    actual_break = min(def_break, space)
                    if force_break and space >= 5:
                        actual_break = max(actual_break, min(SHORT_BREAK, space))
            else:
                next_name = str(get_attr(next_t, "task_name", "")).strip().lower()
                next_sem = get_semantic_window(next_name)
                next_is_meal = (next_name in MEALS) or (next_sem is not None and next_sem[0] in ("breakfast", "lunch", "evening_snacks", "dinner"))
                next_dur = int(get_attr(next_t, "duration", 30))
                space = nfs - current_time
                max_hard_break = space - next_dur
                if next_is_meal:
                    w_s_next, w_e_next = (next_sem[1], next_sem[2]) if next_sem else MEALS.get(next_name, (0, day_end_time))
                    max_w_break = max(0, w_e_next - current_time)
                    max_allowed = min(max_hard_break, max_w_break)
                else:
                    max_allowed = max_hard_break

                if skip_break or max_allowed < 5:
                    actual_break = 0
                else:
                    actual_break = min(def_break, max_allowed)
                    if force_break and max_allowed >= 5:
                        actual_break = max(actual_break, min(SHORT_BREAK, max_allowed))

            if actual_break > 0 and current_time + actual_break <= day_end_time:
                b_title = "Long Break" if actual_break >= 20 else "Short Break"
                schedule.append({
                    "start": current_time,
                    "end": current_time + actual_break,
                    "title": b_title,
                    "category": "break",
                    "formatted": f"{minutes_to_time(current_time)} - {minutes_to_time(current_time + actual_break)} | {b_title}"
                })
                current_time += actual_break
        else:
            space = day_end_time - current_time
            def_break = LONG_BREAK if is_meal else SHORT_BREAK
            if space >= def_break and current_time + def_break <= day_end_time:
                b_title = "Long Break" if def_break >= 20 else "Short Break"
                schedule.append({
                    "start": current_time,
                    "end": current_time + def_break,
                    "title": b_title,
                    "category": "break",
                    "formatted": f"{minutes_to_time(current_time)} - {minutes_to_time(current_time + def_break)} | {b_title}"
                })
                current_time += def_break

    # Sort final schedule chronologically
    schedule.sort(key=lambda item: item["start"])

    # ---------- Fill remaining free time ----------
    final_blocks = []
    last_end = day_start
    for item in schedule:
        if item["start"] > last_end:
            final_blocks.append({
                "start": last_end,
                "end": item["start"],
                "title": "Free / Buffer Time",
                "category": "free",
                "formatted": f"{minutes_to_time(last_end)} - {minutes_to_time(item['start'])} | Free / Buffer Time"
            })
        final_blocks.append(item)
        last_end = max(last_end, item["end"])

    if last_end < day_end_time:
        final_blocks.append({
            "start": last_end,
            "end": day_end_time,
            "title": "Free / Buffer Time",
            "category": "free",
            "formatted": f"{minutes_to_time(last_end)} - {minutes_to_time(day_end_time)} | Free / Buffer Time"
        })

    return {
        "schedule": final_blocks,
        "warnings": warnings,
        "conflicts": conflicts,
        "ordering_mode": mode,
    }
