# Money flows

When a table records transfers between accounts (a payments system, an escrow platform, an
interbank file, a general ledger with "from" and "to"), Moceg treats it as a **graph**: accounts are
nodes, transfers are edges. It then looks for the shapes that matter in fraud and money-laundering
work: accounts that pass money straight on, money that goes round in a circle, and accounts with far
more counterparties than anyone else. Every result is a SQL count or sum. Code: `src/moceg/flows.py`.

## When it runs

Two identifier columns are read as **sender** and **receiver** when their names say so (`sender`,
`from`, `payer`, `orig`, `source`, `debtor` … and `receiver`, `to`, `payee`, `dest`, `beneficiary`,
`creditor` …) and they share at least one value (the same accounts appear on both sides), or both
names are explicit. The amount is the measure named like `amount`, `value`, `payment`, or else the
largest one; the time is the first date column, or a `step`/`hour`/`period` number (as in PaySim).

## Per-account fingerprint

For every account: transfers out and in, amount out and in, distinct counterparties out and in, and
net (in − out). From these:

* `only_send`, `only_receive`, `send_and_receive` account counts, `self_transfers`, `distinct_links`;
* a **degree fingerprint**: how many accounts have 1, 2–5, 6–20, 21–100 and over 100 transfers;
* top accounts by volume.

## Pass-through

**Balanced pass-through**: an account that receives and sends, where what goes out is within 2% of
what came in over the whole file:

```text
in_amount > 0, out_amount > 0, |in_amount − out_amount| ≤ 0.02 × in_amount
```

**Rapid pass-through**: an account that receives a transfer and, **within 48 hours**, sends on
between 90% and 100% of that amount to someone **other than the sender**. Each such incoming–outgoing
pair is a "hop"; accounts are ranked by hops. With a step number instead of a timestamp, the window
is 48 steps.

The two tests answer different questions. Balanced pass-through is about totals over the whole
period and, in random data, catches some ordinary accounts whose in and out happen to balance (18 of
the 608 accounts in the example transfers). Rapid pass-through is about individual payments being
forwarded fast, which is the behaviour of a conduit. An account in both lists, like `PASS1` in the
example (received 5,000, sent 4,990 the same day), deserves attention first.

## Round trips

A pays B and B pays A. For each pair of accounts with transfers in both directions, the totals each
way are compared; the round trip is **matched** when the larger total is at most 10% above the
smaller:

```text
matched = max(A→B, B→A) ≤ 1.1 × min(A→B, B→A)
```

From the example: 23 pairs trade both ways, 3 are matched, including the planted `RT1 ↔ RT2`
(300 each way) and `AC00235 ↔ AC00366` (1,055.16 and 1,116.33, within 10%).

## Loops of three

A → B → C → A, with the same 10% rule on the three legs. Only accounts that both send and receive
can be in a loop. The search is a three-way self-join of the edges, which grows with the product of
each account's in- and out-counterparties; if that product summed over accounts exceeds 50 million
(hub accounts with thousands of counterparties), the search is skipped and the report says so, rather
than exhausting memory.

From the example: 91 loops of three exist, one is matched: `LOOP1 → LOOP2 → LOOP3 → LOOP1`, 900 on
every leg.

## Fan-in and fan-out outliers

The number of distinct senders to an account (fan-in) and receivers from it (fan-out) is compared
with all accounts using a robust threshold:

```text
threshold = median + 8 × max(1.4826 × MAD, 1)
```

Accounts above it collect from, or pay out to, unusually many parties: collection accounts, payroll,
or the hub of a mule network. In the example transfers, counterparties are spread evenly, so the
threshold is 29.7 and no account exceeds it.

## Example: the example transfers

```text
Flows (sender_account → receiver_account): 4,007 transfers, 608 accounts; 18 balanced pass-through,
25 rapid pass-through, 3 matched round trips (of 23), 1 matched loops of three (of 91)
```

The three planted patterns (a loop, a pass-through account and a round trip) are all found, and the
[classes](classes-and-anomalies.md) module puts the eight planted accounts in a class of their own
("high share of counterparties in class 2": they only deal with each other).

## Reading it

* "Matched" uses a 10% band, so a loop that skims 5% per hop is still found.
* These are shapes, not verdicts. A round trip is also what a refund looks like; a pass-through is
  also what a payment processor looks like. Use them to choose where to look, then read the rows.
* The [ledger](ledger.md) module answers the same pass-through question inside one account's
  statement, with exact amounts.
