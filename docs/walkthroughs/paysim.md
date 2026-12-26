# Walkthrough: mobile money (PaySim)

**Dataset:** [Synthetic Financial Datasets For Fraud Detection on Kaggle](https://www.kaggle.com/datasets/ealaxi/paysim1),
by E. A. Lopez-Rojas, licence **CC BY-SA 4.0**. PaySim simulates mobile-money transactions from the
logs of a real service (Lopez-Rojas, Elmir and Axelsson, "PaySim: A financial mobile money simulator
for fraud detection", EMSS 2016). Columns: `step` (hour), `type`, `amount`, `nameOrig`,
`oldbalanceOrg`, `newbalanceOrig`, `nameDest`, `oldbalanceDest`, `newbalanceDest`, `isFraud`,
`isFlaggedFraud`. The file has 6.4 million rows; this walkthrough reads the first 200,000.
The results below are derived from PaySim and shared under the same licence.

```bash
kaggle datasets download ealaxi/paysim1 --unzip -p paysim
moceg analyze paysim/PS_20174392719_1491204439457_log.csv --max-rows 200000 --json paysim.json
```

## What Moceg reports

```text
PS_20174392719_1491204439457_log: 200,000 rows, 11 columns
Column roles: measure: step, amount, oldbalanceOrg, newbalanceOrig, oldbalanceDest, newbalanceDest; category: type; account: nameOrig, nameDest; flag: isFraud; constant: isFlaggedFraud
amount: 3 patterns, 81,756 exception rows
    25.48%  amount = oldbalanceOrg − newbalanceOrig
    20.78%  amount = newbalanceOrig − oldbalanceOrg
    12.87%  amount = newbalanceDest − oldbalanceDest
Classes of accounts: 11 learned from 200,000 entities (4 refinement passes using who they deal with, classes per pass 10 → 10 → 10 → 11 → 11, not yet stable); 1275 fit no class
   class 1: 52,024 entities, 52,025 rows: money out only, mostly CASH_OUT
   class 2: 48,397 entities, 48,398 rows: money out only, mostly PAYMENT
   class 3: 22,541 entities, 22,541 rows: money out only, mostly CASH_IN
   …
   class 11: 1,446 entities, 1,446 rows: money out only, mostly DEBIT
Unusual amounts for their type: 696 rows
Flows (nameOrig → nameDest): 200,000 transfers, 294,797 accounts; 0 balanced pass-through, 0 rapid pass-through, 0 matched round trips (of 0), 0 matched loops of three (of 0)
Done in 19.40s
```

### One column, three formulas, and 41% of rows that follow none

`amount` should be the change in a balance, and Moceg finds exactly that, three ways:

| Pattern | Rows | Meaning |
| --- | --- | --- |
| `amount = oldbalanceOrg − newbalanceOrig` | 25.48% | the sender's balance went down by the amount (payments, transfers, cash out) |
| `amount = newbalanceOrig − oldbalanceOrg` | 20.78% | the sender's balance went **up** by the amount: in PaySim, `CASH_IN` is recorded from the customer's side |
| `amount = newbalanceDest − oldbalanceDest` | 12.87% | the receiver's balance went up by the amount |

The remaining **81,756 rows (41%) follow none of them**. The largest exceptions show why:

| row | amount | oldbalanceOrg | newbalanceOrig | oldbalanceDest | newbalanceDest |
| --- | --- | --- | --- | --- | --- |
| 84416 | 6,419,835.27 | 31,784.00 | 0.00 | 0.00 | 6,691,744.85 |
| 16720 | 5,677,662.29 | 0.00 | 0.00 | 8,427,389.99 | 13,688,613.94 |

A customer with 31,784 sends 6.4 million, and the balance simply drops to zero. PaySim's balances
are known not to reconcile for many rows (merchant balances are not tracked, and some transfers
empty an account of less than the amount). An auditor given real data that looked like this would
have a finding on the first screen: the amounts are not supported by the balances. Moceg puts the
condition for all 81,756 rows in `exception_sql`, so they can be exported in one query.

No column decides which pattern applies (the shares overlap across `type`), so the report gives no
"when" clause: the engine only states a deciding column when it predicts the pattern for at least
95% of rows. See [Formula discovery](../concepts/formula-discovery.md#step-6-which-column-decides-the-pattern).

### Classes of accounts, and why "not yet stable" is honest

Each of the 200,000 entities (the engine caps classification at 200,000) is described by direction,
transaction types and amounts, then by the classes of its counterparties. The classes mostly
follow the transaction type, which is what PaySim generates; classes 8 and 9 are pairs of accounts
that deal mainly with each other's class. After four passes the count was still moving (10 → 11), so
the report says "not yet stable" instead of pretending to convergence. 1,275 accounts fit no class
and 696 rows have an amount unusual for their type.

### Why the money-flow checks find nothing here

The flows module needs accounts that both receive and send. In this extract, 277,693 of 294,797
accounts appear exactly once, and no account both sends and receives (`send_and_receive: 0`):
customers (`C…`) send, merchants and receivers do not send on. With no account in the middle, there
can be no pass-through, round trip or loop, and the report says 0 of 0 rather than inventing some.
What it does find is fan-in: 4,106 receiving accounts collect from more than 9 different senders,
where the typical receiver has one (the threshold is the median plus 8 robust standard deviations). See [Money flows](../concepts/money-flows.md).

### Audit tests

| Test | Result |
| --- | --- |
| Benford, amount | MAD 0.014 (first digit, marginal conformity), 0.0014 (first two, acceptable) |
| Benford, oldbalanceOrg | first two digits: nonconformity, spikes at 10, 20, 50 (round opening balances) |
| Round amounts, amount | 0.11% are multiples of 10: nothing unusual |
| Duplicates on amount + type | 1,134 groups, 2,279 rows |

The amounts themselves conform to Benford's law well enough; the balances are where this data
breaks its own rules.

### Checking against the fraud label

PaySim marks simulated fraud in `isFraud`. Moceg never reads labels to learn (it is unsupervised),
but you can check its findings against them afterwards:

```python
from moceg import open_dataset, analyze

f = "paysim/PS_20174392719_1491204439457_log.csv"
ds = open_dataset(f, max_rows=200_000)
rep = analyze(f, dataset=ds)

amt = next(x for x in rep["formulas"] if x["target"] == "amount")
print(ds.sql(f"""SELECT type, ({amt['exception_sql']}) AS breaks_balance, count(*) rows, sum(isFraud) fraud
                 FROM clean GROUP BY ALL ORDER BY type, breaks_balance"""))

cls = rep["classes"][0]
odd = [o["entity"] for o in cls["outliers"]]
print(ds.sql("SELECT count(*), sum(isFraud) FROM clean WHERE list_contains(?, nameOrig)", [odd]))
```

## In Moceg Suite

The same file imported into Moceg Suite, with a screenshot of each screen, is in the Suite's
walkthroughs.
