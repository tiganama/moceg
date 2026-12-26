# Report reference

`analyze()` returns one dictionary, and `moceg analyze --json` writes the same thing to a file. It is
JSON-safe (numbers, strings, lists, dictionaries; missing values are `null`). Row numbers (`__row`,
`row`, `row_numbers`) are **0-based positions in the source file**; add 1 to get a spreadsheet's
data-row number. This page lists every top-level key and the fields most often used.

## Top level

| Key | Type | Meaning |
| --- | --- | --- |
| `dataset` | string | name (file name without extension, or the `name` you passed) |
| `rows`, `columns` | int | size of the table |
| `load_notes` | list of strings | what loading could not keep exactly as in the file (empty when everything was read as is) |
| `roles` | {role: [columns]} | columns per [role](../concepts/profiling.md#roles) |
| `profile` | list | one entry per column, below |
| `formulas` | list | one entry per calculated column, below |
| `text` | list | one entry per fingerprinted text column |
| `ledger` | object or null | |
| `classes` | list | one entry per kind of entity |
| `unusual_rows` | list | one entry per kind of entity that has a template or category |
| `flows`, `logs`, `time` | object or null | |
| `modules_run` | list | which of `formulas, text, ledger, classes, flows, logs, time` found something |
| `module_errors` | {module: message} | modules that failed; the rest of the report is complete |
| `timings` | {step: seconds} | `load_s`, `profile_s`, `discovery_s`, `audit_s`, `classes_s`, `modules_s`, `total_s` |

## `profile[]`

`name`, `dtype` (DuckDB type after cleaning), `role`, `non_null`, `nulls`, `null_pct`, `distinct`,
`distinct_pct`, `decimals` (null = free floating point), `min`, `max`, `mean`, `median`, `std`,
`zeros`, `negatives`, `outliers` (robust z > 6), `top_values` ([[value, count], …]), `cleaned`
(how a text column was converted, or null), `notes`.

## `formulas[]`

| Field | Meaning |
| --- | --- |
| `target` | the calculated column |
| `patterns[]` | `rule` (`total = subtotal + tax − discount`), `expression`, `formula` (in the [formula language](formula-language.md)), `kind` (`linear`, `product`, `quotient`), `operands`, `sample_support_pct`, `rows_matching` and `coverage_pct` (full table), `applies_when` (if a column decides the pattern) |
| `pattern_count` | number of patterns |
| `rows` | rows where the target has a value |
| `zero_rows` | rows where it is 0 (not tested) |
| `explained_rows` | rows following one of the patterns |
| `exceptions` | rows following none |
| `uncheckable_rows` | rows where an operand is empty |
| `consistent` | one pattern and no exceptions |
| `pattern_depends_on` | the column (or `x ≠ 0` test) that predicts the pattern, or null |
| `exception_sample` | up to 50 exceptions, largest `delta` first: `__row`, the columns involved, `expected` (from pattern 1), `delta` (actual − expected) |
| `exception_sql` | SQL condition on the `clean` view that selects every exception |

## `text[]`

`column`, `rows`, `distinct_values`, `templates_learned`, `templates_applied`, `rows_matched`,
`rows_unmatched`, `coverage_pct`, `learned_from_rows`, `parties_found`, `rows_with_party`, and
`template_sql` and `party_sql` (expressions on the dataset view: the template id and the name of a row),
`templates[]` with `id`, `template`, `rows`, `share_pct`, `examples`, `variable_slots[]` (`slot`,
`distinct_in_sample`, `recurring_values` [[value, count], …], `is_party`).

## `ledger`

| Field | Meaning |
| --- | --- |
| `roles` | `mode` (`debit_credit`, `direction`, `signed`), the columns used, `orientation_from`, `time`, `decimals` |
| `in_rows`, `in_amount`, `out_rows`, `out_amount`, `zero_rows`, `net`, `first`, `last` | totals |
| `balance` | `column`, `row_order`, `per` (account column, if per account), `rule`, `rows_checked`, `consistent_pct`, `breaks`, `wrong_balance_rows`, `balance_jumps`, `opening_balance`, `closing_balance`, `break_sample[]` (`row`, `at_time`, `previous_balance`, `movement`, `expected_balance`, `balance`, `delta`), `break_row_ids` |
| `by_template[]` | `template`, `in_n`, `in_amt`, `out_n`, `out_amt`, `parties` |
| `parties` | `total`, `only_send_in`, `only_receive_out`, `both_directions` |
| `top_parties[]`, `two_way_parties[]` | `party`, `in_n`, `in_amt`, `out_n`, `out_amt`, `first_seen`, `last_seen`, `net` |
| `pairing` | `inflows`, `matched`, `unmatched`, `matched_pct`, `matched_amount`, `holding_time[]`, `median_hold_days`, `returned_to_same_source`, `returned_to_same_source_within_1_day`, `routes[]` (`in_via`, `out_via`, `pairs`, `amount`), `party_to_party_top[]`, `largest_unmatched_inflows[]`, `peak_outstanding` (`amount`, `at`) |

## `classes[]`

| Field | Meaning |
| --- | --- |
| `entity`, `source` | what was classified (`accounts`, `hosts`, `parties in <column>`, or a column name) and from which module |
| `entities`, `entities_capped` | how many (capped at 200,000) |
| `classes_found` | |
| `iterations[]` | per pass: `iteration`, `uses`, `classes`, `changed`, `classes_found_among_misfits`, and `silhouette` on pass 0 |
| `converged` | the last pass changed fewer than 1% of entities |
| `classes[]` | `class`, `name`, `entities`, `rows`, `traits[]` (`trait`, `class`, `everyone`, `strength`), `examples`, `members` (up to 2,000) |
| `entities_fitting_no_class` | count |
| `outliers[]` | `entity`, `rows`, `nearest_class`, `distance`, `why[]` (`trait`, `value`) |
| `features` | the traits used |

## `unusual_rows[]`

`kind_column` (template or category column), `rows`, `by_kind[]` (`kind`, `rows`), `top[]`
(`kind`, `ent`, `at_time`, `amount`, `z`).

## `flows`

`roles` (`source`, `destination`, `amount`, `time`, `time_is_timestamp`, `shared_accounts`),
`transfers`, `accounts`, `total_amount`, `self_transfers`, `only_send`, `only_receive`,
`send_and_receive`, `distinct_links`, `degree_fingerprint[]`, `top_accounts[]`,
`pass_through_accounts`, `pass_through_top[]`, `pass_through_ids`, `rapid_pass_through_accounts`,
`rapid_pass_through_top[]`, `rapid_pass_through_ids`, `round_trips`, `matched_round_trips`,
`round_trips_top[]`, `matched_round_trip_ids` (`"A|B"`), `loops_of_three` (null when skipped),
`matched_loops`, `loops_top[]`, `matched_loop_ids`, `loops_note`, `fan_in_threshold`,
`fan_in_outliers`, `fan_in_top[]`, `fan_out_threshold`, `fan_out_outliers`, `fan_out_top[]`.

## `logs`

`roles` (`source`, `destination`, `time`, `port`, `bytes`), `events`, `sources`, `destinations`,
`first_seen`, `last_seen`, `total_volume`, `distinct_pairs`, `top_sources[]`, `top_destinations[]`,
`top_pairs[]`, `top_ports[]`, `rare_ports[]`, and with a timestamp: `bursts`, `bursts_top[]`
(`src`, `hour`, `events`, `usual_median`, `usual_mad`), `burst_keys`, `scans`, `scans_top[]`,
`scan_sources`, `new_destinations_top[]`, `activity_by_hour_of_day[]`. Without one: `note`.

## `time`

`column`, `first_day`, `last_day`, `active_days`, `span_days`, `missing_days`, `median_rows_per_day`,
`unusual_days[]` (`day`, `rows`, and `amount` for money flows), `amount_column` and
`median_amount_per_day` (money flows only), `by_weekday[]` (`weekday` 1 = Monday, `n_rows`).

## Audit test results

The functions in `moceg.caat` return their own dictionaries; see
[Audit tests](../concepts/audit-tests.md) for the fields.
