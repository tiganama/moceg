# Statistics primer

The handful of statistical ideas Moceg uses, in plain terms, with where each one is used.

## Median and MAD (robust centre and spread)

The **median** is the middle value when values are sorted. The **median absolute deviation** (MAD)
is the median of the distances from the median:

```text
values      2, 3, 3, 4, 50
median      3
distances   1, 0, 0, 1, 47
MAD         1
```

The mean of the same values is 12.4 and the standard deviation 21.0: one extreme value drags both. The
median and MAD ignore it, so the extreme value still stands out. Multiplying the MAD by **1.4826**
makes it comparable to a standard deviation when the data is normally distributed.

Used in: column outliers, unusual days, bursts, fan-in and fan-out, misfit entities, unusual rows
per kind.

## Robust z-score

How many robust standard deviations a value is from the median:

```text
z = (x − median) / (1.4826 × MAD)
```

Moceg uses high thresholds (6 for outliers, unusual days and unusual rows, 8 for bursts and fan-in
or fan-out) because it scans many columns, days, hosts or kinds at once. With thousands of tests, a
threshold of 3 would produce many false alarms by chance alone; 6 almost never fires on ordinary
variation. When the MAD is zero (most values identical) a floor is used (1 count, or 0.25 in scaled
units) so the test does not flag every value that differs at all.

## Interquartile range (IQR)

The 75th percentile minus the 25th percentile: the spread of the middle half of the data. IQR / 1.349
equals the standard deviation for normal data. Used to scale entity traits before clustering.

## Rounding tolerance

Not statistics, but central to formula discovery. A value stored with d decimals can be off by up to
half a unit of its last decimal (0.005 for cents) if it was rounded, or just under one unit if it was
truncated. Errors add through a formula: for `y = a + b − c` with cents everywhere, the largest
honest difference is 0.00999 + 3 × 0.005 ≈ 0.025. See
[Formula discovery](formula-discovery.md#step-1-equal-within-rounding-the-tolerance).

## Shuffle (permutation) test

To check whether a relationship is real or luck, break the link between columns by shuffling the
rows of some of them, and count again. If the shuffled version matches nearly as often, the original
match was luck. Moceg's margin is five times the square root of the shuffled count, about five
standard deviations of a chance count. Used in formula discovery.

## Least squares and RANSAC

**Least squares** finds the coefficients that make a linear formula's squared errors as small as
possible. It is pulled by every row, including errors and rows that follow another formula.
**RANSAC** (random sample consensus) fits on a few random rows many times, keeps the fit that the
most rows agree with (within tolerance), and refits on those rows only. Errors and other patterns are
then simply ignored. Used for fitted formulas with clean coefficients.

## k-means

Groups items so that each is close to the average (centre) of its group: assign each item to the
nearest centre, move each centre to the average of its items, repeat until nothing moves. The
number of groups k must be chosen; Moceg chooses it by silhouette. **k-means++** picks starting
centres spread apart, which makes results better and more stable. Used to learn classes of entities.

## Silhouette

For one item: a = average distance to the other members of its group, b = average distance to the
members of the nearest other group, silhouette = (b − a) / max(a, b). Near 1: clearly in the right
group. Near 0: between two groups. Negative: probably in the wrong one. Averaged over items it scores
a whole clustering; Moceg averages per class first so small classes count equally, and treats an
average below 0.25 as "no real structure".

## Benford's law, chi-square and MAD conformity

In many collections of amounts that span several orders of magnitude, the leading digit d appears
with probability log₁₀(1 + 1/d). The **chi-square** statistic sums (observed − expected)² / expected
over the nine digits; above 15.51 the difference would occur by chance less than 5% of the time
(8 degrees of freedom). Because chi-square flags tiny deviations in large files, Nigrini's **mean
absolute deviation** between observed and expected proportions, with fixed conformity bands, is
the main reading. See [Audit tests](audit-tests.md#benfords-law).

## z-test for a proportion

Used per Benford digit: is the observed share p_obs significantly different from the expected
p_exp, given n values?

```text
z = (|p_obs − p_exp| − 1/(2n)) / √(p_exp (1 − p_exp) / n)
```

The 1/(2n) term is a continuity correction (counts are whole numbers). z above 3 is reported as a
spike.

## HyperLogLog (approximate distinct counts)

Counting distinct values exactly needs memory proportional to the number of distinct values.
HyperLogLog estimates it from a small fixed-size sketch, within a few percent. Moceg uses DuckDB's
`approx_count_distinct` and recounts exactly when the estimate is under 10,000, where roles are
decided.

## Reservoir sampling

Draws a uniform random sample of fixed size in one pass over a table of unknown length. DuckDB's
`USING SAMPLE reservoir(n ROWS) REPEATABLE (seed)` gives the same sample every run.

Moceg's report is **deterministic**: the same file gives the same report on any machine, with any
number of threads, in memory or in a DuckDB file (a test checks this). Three things make that hold.
Samples are drawn from the table in its stored order with a fixed seed. Where rows come out of a
grouping in whatever order DuckDB's threads finish, Moceg sorts them before using them (for the text
module it picks the sample of distinct values by a hash of the value, not at random). And sums over
millions of rows, which can differ in their last bits between runs, are rounded to 10 significant
digits before entities are clustered, so that noise cannot move an entity from one class to another.
Medians are exact (`median`), not estimated.
