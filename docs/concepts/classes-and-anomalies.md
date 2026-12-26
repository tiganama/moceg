# Self-learning classes and anomalies

Most tables are about **entities**: the customers of an invoice file, the parties named in a bank
statement, the accounts of a payment system, the hosts of a network log. Moceg learns what kinds of
entities exist **without labels, without keyword lists and without a trained model**, explains each
kind in plain words, and lists the entities and rows that fit no kind. It then **re-learns** the
kinds using who each entity deals with, pass after pass, until they stop changing. That second
step is what finds collectors and cash-out accounts that behave like everyone else on their own.
Code: `src/moceg/classify.py`.

## Which entities

| The table has | Entities | Counterparties ("who they deal with") |
| --- | --- | --- |
| a ledger with a fingerprinted text column | parties named in the text | parties paired in and out by the [ledger](ledger.md) |
| a sender and a receiver | accounts (each transfer counts for both) | the other side of each transfer |
| source and destination addresses | hosts | the other side of each event |
| none of the above | a column of recurring names or codes (customer, merchant, card, user, vendor, employee …) with 20 or more distinct values | none |

## Step 1. A behaviour fingerprint per entity

For every entity, one row of numbers is computed in SQL over all its rows (only this one row per
entity ever reaches Python, up to 200,000 entities):

| Trait | Formula | Present when |
| --- | --- | --- |
| rows | ln(count) | always |
| active days | ln(1 + distinct dates) | a date column exists |
| days between first and last row | ln(1 + span in days) | a date column |
| weekend share | share of rows on Saturday or Sunday | a date column |
| night share (00–06) | share of rows before 06:00 | timestamps with times |
| typical amount (log) | mean of ln(1 + \|amount\|) | an amount |
| amount spread (log) | standard deviation of ln(1 + \|amount\|) | an amount |
| round-amount share | share of amounts that are multiples of 1,000 (or of 10, under 1,000) | an amount |
| share of rows that are money in | share with a positive signed amount | ledger and flows |
| distinct counterparties | ln(1 + distinct counterparties) | flows and logs |
| share of each kind | share of rows in each of the 6 most common templates, categories or ports, and ln(distinct kinds) | a template or category column |

Logarithms make "5 rows versus 50" as different as "500 versus 5,000", which matches how
behaviour differs in practice and keeps very large entities from dominating.

## Step 2. Robust scaling

Traits have different units, so each is rescaled to "typical spreads from the typical value":

```text
z = (x − median) / (IQR / 1.349)        clipped to −5 … +5
```

IQR is the interquartile range (75th minus 25th percentile); divided by 1.349 it equals the standard
deviation for normal data, but a few extreme entities cannot inflate it. Clipping stops one wild
entity from deciding the classes on its own.

## Step 3. Learn classes: k-means with k chosen by silhouette

**k-means** splits the entities into k groups so that each entity is as close as possible
(straight-line distance across all traits) to the centre (average) of its group. Moceg starts it
with k-means++ (each new starting centre is picked far from the existing ones), runs it three
times with fixed seeds and keeps the tightest result.

**How many classes?** For k = 2 to 6, Moceg computes the **silhouette** of each entity:

```text
a = average distance to the members of its own class
b = average distance to the members of the nearest other class
s = (b − a) / max(a, b)          between −1 (wrong class) and 1 (clearly in the right class)
```

and averages it **per class first, then across classes** (a macro average), so a small, tight group
counts as much as one big loose class. The k with the best score wins, but a larger k must beat a
smaller one by at least 0.02. If even the best is under 0.25, there is no clear split of the bulk and
Moceg starts from a single class. Classes are learned on up to 3,000 entities (silhouette on 1,500)
and every entity is then assigned to its nearest centre.

## Step 4. Find the small groups k-means misses

k-means is good at splitting the bulk of the data and bad at small tight groups (twenty mule
accounts among two thousand): they get swallowed by a big class as its outliers. So Moceg "peels":

1. In each class, compute each member's distance to the centre. Members beyond
   median + 4 × MAD of those distances are **misfits**.
2. Cluster the misfits among themselves (k = 2 to 5, chosen by silhouette).
3. Keep a misfit group as a **new class** if it has enough members and is tight: its members' average
   distance to their own centre is less than half their distance to the old class centre.
4. Re-run k-means with the new centres added, and repeat (up to 4 rounds, at most 3 new classes per
   round, at most 12 classes).

Finally, any two classes that are not really apart (their pairwise silhouette is under 0.25) are
merged.

## Step 5. Iterate with who they deal with

A collector in a mule network may have the same number of transfers, the same amounts and the same
hours as an ordinary customer. What differs is **who it deals with**: it receives from feeders and
pays cash-out accounts. Moceg adds two blocks of traits to every entity:

* **counterparties' behaviour**: the average of its counterparties' traits, weighted by the number of
  transfers with each (weight 0.7);
* **share of counterparties in each class**: for example 77% of its counterparties are in class 3
  (weight 2.0).

Then it re-learns the classes starting from the previous centres, peels again, and repeats. The
second block changes every time classes change, so each pass can sharpen the next. It stops when
the number of classes stays the same and fewer than 1% of entities changed class (at most 4
passes). The report keeps the history: `iterations` lists, for each pass, the classes, how many
entities changed, and how many classes were found among the misfits.

### Example: a mule network

The test file `tests/synth.py::mule_network` has 2,000 ordinary accounts, 150 feeders, 30
collectors and 6 cash-out accounts. Every account makes 5 transfers with the same amount
distribution; only the pattern of who pays whom differs (feeders pay collectors, collectors pay
cash-out). Moceg's passes:

| Pass | Uses | Classes | Entities that changed class |
| --- | --- | --- | --- |
| 0 | behaviour only | 4 (silhouette 0.20) | |
| 1 | + who they deal with | 6 | 179 |
| 2 | + who they deal with | 6 | 43 |
| 3 | + who they deal with | 6 | 6 (stable) |

The final classes:

| Class | Entities | Name | Truth |
| --- | --- | --- | --- |
| 3 | 157 | money out only, high share of counterparties in class 4 | all 150 feeders (+7 ordinary) |
| 4 | 31 | high share of counterparties in class 3, high share of counterparties in class 6 | all 30 collectors |
| 6 | 6 | high share of counterparties in class 4, high counterparties' rows | all 6 cash-out accounts |
| 1, 2, 5 | 1,992 | variations of ordinary behaviour | ordinary accounts |

Class 4's traits read like an investigator's note: 77% of its counterparties are feeders (2% for
everyone), 15% are cash-out accounts (0% for everyone), its counterparties mostly send money (16%
of their rows are money in, versus 52%), and it has more transfers (median 24 versus 10).

## Step 6. Explain and name each class

For each class and each trait, the gap between the class average and the overall average is
measured in standard deviations. The (up to) four traits with a gap of at least 0.5 are the class's
**traits**, shown as "class value vs everyone" (`share of counterparties in class 3: 77% vs 2%`).
The name is built from the first two: "high …"/"low …" for numbers, "mostly …"/"rarely …" for
shares of a kind, "many …"/"few …" for distinct counts, and "money in only"/"money out only" when
that holds for 95% of the class's rows. A class with no strong trait is "typical".

## Anomalies

**Entities that fit no class.** For each class of 10 or more members, the distance of each member
to the class centre is compared with the class's own spread: beyond median + 6 × MAD (MAD at least
0.25), the entity fits no class. Each comes with the three traits furthest from its class, for
example:

```text
172.16.0.9 (918 rows, distance 19.58): night share (00-06) 74%; round-amount share 66%; ...
```

(the host hit by the port scan in the example network log: hundreds of tiny 60-byte events in the
night).

**Rows unusual for their kind.** For each template or category with at least 30 rows, Moceg takes
ln(1 + |amount|) of every row and its robust z-score against that kind's median and MAD; rows with
|z| > 6 are listed. A 50,000 transfer is normal in general, but if every other row of
`TRSF E-BANKING DB …` is in millions, it is unusual **for that kind**:

```text
Unusual amounts for their template: 15 rows
  TRSF E-BANKING DB | {n:10} {text} | REF{code}   LINA HARTONO   2026-01-06 15:00   −50,000   z = −7.43
```

Comparing within a kind is what makes the test sharp: across the whole column, the same row would
be far from extreme.

## Limits

* Classes describe behaviour in this file. They are not labels like "fraud"; a class of
  "money in only, high round-amount share" could be lenders, or payroll.
* Fewer than 20 entities: no classes are learned.
* Distances depend on which traits exist; a file without dates or amounts gives coarser classes.
* Everything is seeded and deterministic (same file, same classes, whatever the machine or thread count; see [reservoir sampling](statistics-primer.md#reservoir-sampling)), but adding rows can change the classes, as it should.
