package org.personalhub.metrics

import java.time.LocalDate

/** Days shown on the phone. Recorders keep longer histories so a late upload loses nothing. */
internal object RecentDays {
    const val COUNT = 7
    fun oldest(today: LocalDate): LocalDate = today.minusDays(COUNT - 1L)
    fun shows(day: String, today: LocalDate): Boolean = LocalDate.parse(day) >= oldest(today)
}
