package com.smartscheduler.app.data.model

import org.junit.Assert.assertEquals
import org.junit.Test

class OrderingModeTest {

    @Test
    fun `fromApiValue defaults to STRICT_INPUT_ORDER for null or unknown`() {
        assertEquals(OrderingMode.STRICT_INPUT_ORDER, OrderingMode.fromApiValue(null))
        assertEquals(OrderingMode.STRICT_INPUT_ORDER, OrderingMode.fromApiValue("UNKNOWN"))
        assertEquals(OrderingMode.STRICT_INPUT_ORDER, OrderingMode.fromApiValue("STRICT_INPUT_ORDER"))
        assertEquals(OrderingMode.INTELLIGENT_REORDERING, OrderingMode.fromApiValue("INTELLIGENT_REORDERING"))
    }

    @Test
    fun `ScheduleRequestDto defaults orderingMode to STRICT_INPUT_ORDER`() {
        val request = ScheduleRequestDto(
            dayStart = 540,
            dayEnd = 1380,
            tasks = listOf(TaskCreateDto(taskName = "Study", duration = 30, inputOrder = 0))
        )
        assertEquals("STRICT_INPUT_ORDER", request.orderingMode)
        assertEquals(0, request.tasks[0].inputOrder)
    }
}
