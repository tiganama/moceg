# Activity over time

When a table has a date or timestamp column, Moceg counts rows per calendar day and reports the
period covered, the days with no rows, the days that are unusually busy or quiet, and activity per
weekday. Code: `src/moceg/timeseries.py`.

## Method

```text
n_d          = rows on day d (days with at least one row)
median       = median of n_d
spread       = max(1.4826 × MAD of n_d, 1)
unusual day  = |n_d − median| > 6 × spread
missing days = (last day − first day + 1) − days with rows
```

The same robust rule as elsewhere (see the [statistics primer](statistics-primer.md)): a day must be
more than six robust standard deviations from a typical day. The 10 most extreme are listed. When the
table is a money flow (a sender, a receiver and an amount), each unusual day also shows its total
amount, and the report gives the median amount per day.

## Example

In the example network log (48 hours of traffic), one day out of three stands out:

```text
Time (timestamp): 2026-03-01 00:00:00 to 2026-03-03 00:00:00, 0 missing days, 1 unusual days
```

The unusual day is 3 March, with 600 rows against a median of 9,595: the 48 hours of normal traffic
end at midnight, and the only rows on 3 March are the planted port scan. In real logs a short day at
the edge of the period is usually a partial day (the export started or stopped mid-day), so check the
edges of the period before reading anything into them; here, the rows of that day are the attack.

For the example invoices (two months, about 33 invoices a day), there are no missing and no unusual
days. In a real ledger, missing days that are business days (a closed branch, a system outage, an
export that skipped a day) and unusual days (a month-end spike, a batch posted twice) are both worth
a look.

## Related

* The [weekend and after-hours test](audit-tests.md#weekend-and-after-hours-activity) counts rows
  by weekday and hour, for a chosen definition of office hours.
* In the Suite, the Time screen shows the daily series with unusual days marked.
