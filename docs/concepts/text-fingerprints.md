# Text fingerprints

Free-text columns such as bank descriptions, log messages, URLs and product codes look
unstructured, but they are almost always a handful of **templates** with changing **slots**:

```text
TRSF E-BANKING CR | 9720395823 RINA SANTOSO | REF973376909365
TRSF E-BANKING CR | 6238142205 EKO WIJAYA | REF120988134512
          ↓ learned template
TRSF E-BANKING CR | {n:10} {text} | REF{code}
```

Moceg learns those templates from the data itself, with **no keyword lists and no language
model**, applies them to every row in SQL, and pulls out the slot that names the counterparty. The
templates then feed the [ledger](ledger.md) (totals per kind of transaction, parties) and the
[classes](classes-and-anomalies.md) (what share of each party's rows is each template).
Code: `src/moceg/textprint.py`.

## Which columns

A text column is fingerprinted when it has at least 20 distinct values, an average length of 10 or
more characters, and on average at least 1.5 separators (space, `|`, `/`, `:`, `;`, `,`, `-`) per
value. Up to three such columns per table, the most structured first.

## Step 1. Tokens

Each value is upper-cased and split into tokens of five kinds:

| Kind | Example | Label in a template |
| --- | --- | --- |
| W, a run of words | `TRSF E`, `BANKING CR`, `RINA SANTOSO` | the words, or `{text}` |
| N, a number | `9720395823` (length 10), `12` | the number, `{n:10}` (6 digits or more keep their length), or `{n}` |
| P, punctuation | `\|`, `-` | always literal |
| C, a code mixing letters and digits | `REF973376909365`, `A1B2C3D4` | `{code}`, with a fixed prefix if there is one |
| H, a long hexadecimal hash | `9F86D081884C7D65…` | `{hex}` |

```text
TRSF E-BANKING CR | 9720395823 RINA SANTOSO | REF973376909365
→ W"TRSF E"  P"-"  W"BANKING CR"  P"|"  N10"9720395823"  W"RINA SANTOSO"  P"|"  C"REF973376909365"
```

Values with the same sequence of token kinds share a **shape**. Shapes are the first, coarse
grouping.

## Step 2. Literal or variable: split until stable

Within a shape, each slot is examined across all values in the group, weighted by how often each
value occurs:

* A slot is a **literal** (a keyword) when a few values cover at least 90% of the group's rows and
  each of them is frequent (at least 2% of the group, and at least a minimum row count). "A few"
  is up to 15 values for words and codes, and up to 3 for numbers, because many repeated numbers
  are periods or IDs, not keywords.
* When a slot has a literal, the group **splits** into one sub-group per literal value (plus one for
  the rest), and each sub-group is examined again, recursively. `TRSF E-BANKING CR …` and
  `TRSF E-BANKING DB …` become two templates this way.
* For word slots, there is a finer split: if a few **first words** start most values and those
  words are **predictably followed** by the same next word (at least 60% of the time), they are
  keywords of their own sub-template. "LOAN" is almost always followed by "RECOVERY"; "JOHN" is
  followed by any surname. That one test separates `INTERNAL FUND TRANSFER {text}` from a slot of
  names, without a dictionary.
* Anything else is a **variable** slot.

When nothing splits any more, the group becomes a template. Inside variable slots, Moceg also looks
for fixed parts shared by at least 90% of values: leading or trailing words (`PT MAJU JAYA {n}`)
and leading digits (`VA PAYMENT 8808{n:8}`, a virtual-account range). Those become part of the
template.

Learning runs on at most 60,000 **distinct** values: the 30,000 most frequent plus a random 30,000
of the rest, each weighted by its count, so rare but well-formed values still teach their template
and memory stays bounded on files with millions of rows.

## Step 3. Apply to every row

Each template compiles to a regular expression (RE2 syntax), and DuckDB assigns every distinct
value of the full column to the most specific template that matches (more fixed characters first).
Templates too rare to keep are merged into a catch-all per shape, so no row is left out. The slot
chosen as the **party** is captured by the same expression, on every row.

Only the variable part is captured. Fixed words around it (`BUYER DEPOSIT {text} REF`) stay outside, so
a person who pays in under one template and receives under another is counted as one party.

## Step 4. Which slot is the party

For each variable slot of a template, Moceg measures **recurrence**: rows in the template divided
by distinct values in the slot. A reference number is different on every row (recurrence ≈ 1); a
counterparty recurs. The score is recurrence × 2 for word slots, × 1.5 for codes, × 1 for numbers
of 8 digits or more (shorter numbers are amounts, counts or periods and are skipped). The highest
score wins, if recurrence is at least 1.2.

In `TRSF E-BANKING CR | {n:10} {text} | REF{code}` (985 rows): the account number and the name
each have 48 distinct values (recurrence 20.5), the reference has 985 (recurrence 1.0). The name
scores 41, the account number 20.5: the **name** is the party. In
`TRSF E-BANKING DB | {n:10} PT MAJU JAYA {n} | REF{code}` the name is fixed text plus a short
number, so the **account number** is the party.

## Example: the example bank statement

```text
Text Keterangan: 9 templates cover 100.0% of rows, 116 parties found in the text
    32.83%  TRSF E-BANKING CR | {n:10} {text} | REF{code}
    18.03%  TRSF E-BANKING DB | {n:10} {text} | REF{code}
    17.03%  BUNGA REKENING 012026
     7.87%  VA PAYMENT 8808{n:8} | {text}
     7.80%  TRSF E-BANKING DB | {n:10} PT MAJU JAYA {n} | REF{code}
     7.63%  BIAYA ADM PLATFORM | PT FINTEK NUSANTARA
     3.83%  BUNGA REKENING 022026
     2.67%  KOREKSI TRANSAKSI | REVERSAL
     2.30%  VA PAYMENT 8808{n:8} | PT MAJU JAYA {n}
```

Things to notice:

* `BUNGA REKENING 012026` and `022026` (interest for January and February) are separate templates:
  the period has only two values, so it is a keyword, not a variable.
* `VA PAYMENT 8808{n:8}` found the fixed `8808` prefix of a 12-digit virtual-account number.
* The report lists, for every variable slot, its **recurring values** with counts: the top senders
  are `EKO WIJAYA` (34 rows), `EKO PRATAMA` (30), `RINA SANTOSO` (28).
* 116 parties were pulled out of 1,996 rows; the other rows (interest, fees, reversals) have no party.

## Output fields

`templates_learned`, `templates_applied`, `coverage_pct` (rows matched by a learned template),
`parties_found`, `rows_with_party`, and per template: `template`, `rows`, `share_pct`, `examples`,
and `variable_slots` with `slot`, `distinct_in_sample`, `recurring_values` and `is_party`. See the
[report reference](../guide/report-reference.md).

## Limits

* Values are upper-cased and trimmed before learning, so `Fee` and `FEE` are the same.
* A slot with very many distinct but meaningful values (product names) stays `{text}`; use the
  [formula language](../guide/formula-language.md) (`EXTRACT`, `CONTAINS`) to build your own groups.
* Very messy text (free-form notes, chat messages) gives many shapes; coverage then tells you how
  much of the column fits a template.

Two more fields let you use the result on the full table: `template_sql` gives the template id of each
row (0 when none fits) and `party_sql` the name found in it. Both are expressions on the dataset's view:

```python
t = report["text"][0]
ds.sql(f"SELECT {t['template_sql']} AS template, count(*) AS n FROM clean GROUP BY 1")
```
