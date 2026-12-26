# Moceg benchmark, 2026-11-30_0941 UTC

Machine: 2.0 CPUs, 4096 MB memory cap, network disabled, Python 3.12.16.

## Synthetic scaling (known answers)

| Dataset | Rows | Moceg seconds | Peak memory MB | Findings |
| --- | --- | --- | --- | --- |
| invoices_100000 | 100,000 | 0.69 | 178 | subtotal: 1 pattern<br>   100.00%  subtotal = qty × price<br>tax: 2 patterns, 9,955 zero rows (pattern depends on region)<br>    60.03%  tax = 0.11 × subtotal  when region in (ID)<br>    30.01%  tax = 0.09 × subtotal  when region in (SG)<br>total: 1 pattern, 294 exception rows<br>    99.71%  total = subtotal + tax − discount |
| invoices_two_patterns_100000 | 100,000 | 0.25 | 156 | tax: 1 pattern<br>   100.00%  tax = 0.1 × subtotal<br>total: 2 patterns (pattern depends on segment)<br>    69.52%  total = subtotal + tax  when segment in (guest)<br>    30.48%  total = subtotal + tax − discount  when segment in (member) |
| transfers_100000 | 100,007 | 2.22 | 473 | Classes of accounts: 2 learned from 3,008 entities (1 refinement passes using who they deal with, classes per pass 2 → 2); 2 fit no class<br>   class 1: 3,000 entities, 200,000 rows: typical<br>   class 2: 8 entities, 14 rows: low share of counterparties in class 1, high share of counterparties in class 2<br>Flows (sender_account → receiver_account): 100,007 transfers, 3,008 accounts; 117 balanced pass-through, 1562 rapid pass-through, 31 matched round trips (of 543), 35 matched loops of three (of 12,069)<br>Time (created_at): 2026-01-01 00:00:00 to 2026-03-31 00:00:00, 0 missing days, 0 unusu |
| netlog_0 | 59,227 | 0.51 | 207 | Classes of hosts: 2 learned from 100 entities (1 refinement passes using who they deal with, classes per pass 2 → 2); 1 fit no class<br>   class 1: 98 entities, 114,890 rows: typical<br>   class 2: 2 entities, 3,564 rows: many dst_port values, high counterparties' round-amount share<br>Logs (src_ip → dst_ip): 59,227 events, 40 sources, 60 destinations, 2 bursts, 1 scans<br>Time (timestamp): 2026-03-01 00:00:00 to 2026-03-03 00:00:00, 0 missing days, 0 unusual days |
| bank_statement_100000 | 100,000 | 2.92 | 263 | Text Keterangan: 8 templates cover 100.0% of rows, 116 parties found in the text<br>    32.73%  TRSF E-BANKING CR | {n:10} {text} | REF{code}<br>    20.36%  BUNGA REKENING {n:6}<br>    18.48%  TRSF E-BANKING DB | {n:10} {text} | REF{code}<br>     7.68%  VA PAYMENT 8808{n:8} | {text}<br>     7.60%  TRSF E-BANKING DB | {n:10} PT MAJU JAYA {n} | REF{code}<br>     7.12%  BIAYA ADM PLATFORM | PT FINTEK NUSANTARA<br>     3.16%  VA PAYMENT 8808{n:8} | PT MAJU JAYA {n}<br>     2.86%  KOREKSI TRANSAKSI | REVERSAL<br>Ledger (Kredit in, Debit out): 65,367 in = 177,678,307,860.18, 34,633 out = 130,814,435 |
| invoices_1000000 | 1,000,000 | 1.33 | 464 | subtotal: 1 pattern<br>   100.00%  subtotal = qty × price<br>tax: 2 patterns, 99,942 zero rows (pattern depends on region)<br>    60.04%  tax = 0.11 × subtotal  when region in (ID)<br>    29.97%  tax = 0.09 × subtotal  when region in (SG)<br>total: 1 pattern, 3,045 exception rows<br>    99.69%  total = subtotal + tax − discount |
| invoices_5000000 | 5,000,000 | 4.05 | 1973 | subtotal: 1 pattern<br>   100.00%  subtotal = qty × price<br>tax: 2 patterns, 499,925 zero rows (pattern depends on region)<br>    59.98%  tax = 0.11 × subtotal  when region in (ID)<br>    30.02%  tax = 0.09 × subtotal  when region in (SG)<br>total: 1 pattern, 14,901 exception rows, 1 zero rows<br>    99.70%  total = subtotal + tax − discount |
| transfers_1000000 | 1,000,007 | 9.46 | 958 | Classes of accounts: 1 learned from 3,008 entities (1 refinement passes using who they deal with, classes per pass 1 → 1); 8 fit no class<br>   class 1: 3,008 entities, 2,000,014 rows: typical<br>Flows (sender_account → receiver_account): 1,000,007 transfers, 3,008 accounts; 358 balanced pass-through, 3004 rapid pass-through, 2691 matched round trips (of 49,755), loop search skipped (hub accounts)<br>Time (created_at): 2026-01-01 00:00:00 to 2026-03-31 00:00:00, 0 missing days, 0 unusual days |
| bank_statement_1000000 | 1,000,000 | 10.57 | 906 | Text Keterangan: 41 templates cover 100.0% of rows, 68 parties found in the text<br>    20.29%  BUNGA REKENING {n:6}<br>    18.43%  TRSF E-BANKING DB | {n:10} {text} | REF{code}<br>    10.19%  {text}-{text} | {n:10} {text} | {code}<br>     7.68%  TRSF E-BANKING DB | {n:10} PT MAJU JAYA {n} | REF{code}<br>     7.66%  VA PAYMENT 8808{n:8} | {text}<br>     7.25%  BIAYA ADM PLATFORM | PT FINTEK NUSANTARA<br>     3.18%  VA PAYMENT 8808{n:8} | PT MAJU JAYA {n}<br>     2.86%  KOREKSI TRANSAKSI | REVERSAL<br>Ledger (Kredit in, Debit out): 652,099 in = 1,773,611,267,888.76, 347,901 out = 1,309,389,601, |

## Kaggle datasets: what Moceg found in the real data

| Dataset | Domain | Rows | Moceg s | Peak MB | ydata-profiling s | ydata peak MB | Modules | Formulas found |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| kaggle/sf-salaries | payroll | 148,654 | 4.5 | 365 | 3.1 | 485 | formulas, text, classes | TotalPayBenefits = Benefits + TotalPay (75.7%, 2 patterns)<br>TotalPay = BasePay + OvertimePay + OtherPay (99.5%) |
| ealaxi/paysim1 | payments / escrow flows | 1,000,000 | 25.4 | 1123 | 13.2 | 1246 | formulas, classes, flows | amount = newbalanceDest − oldbalanceDest (29.7%, 3 patterns) |
| kyanyoga/sample-sales-data | sales | 2,749 | 1.4 | 162 | 0.2 | 279 | formulas, text, classes, time | YEAR_ID = 0.0067 × ORDERNUMBER − 0.0113 × QTR_ID − 0.0718 × MONTH_ID − 0.0002 × QUANTITYORDERED + 0.0009 × ORDERLINENUMBER + 1935.1363 (100.0%)<br>MONTH_ID = 2.7 × QTR_ID (73.8%, 4 patterns)<br>QTR_ID = 0.3 × MONTH_ID (88.5%)<br>SALES = QUANTITYORDERED × PRICEEACH (53.8%) |
| vivek468/superstore-dataset-final | retail finance | 9,627 | 2.4 | 325 | 0.3 | 290 | formulas, text, classes, time | Quantity = 0.3 × Profit (19.4%, 6 patterns) |
| carrie1/ecommerce-data | e-commerce transactions | 541,877 | 5.7 | 616 | 1.4 | 446 | text, classes, time | none |
| mlg-ulb/creditcardfraud | card fraud (PCA features) | 284,807 | 3.5 | 354 | 7.7 | 886 |  | none |
| kartik2112/fraud-detection | card transactions | 500,000 | 5.6 | 472 | 11.1 | 1452 | text, classes, time | none |
| crawford/computer-network-traffic | network traffic | 20,803 | 4.9 | 367 | 0.1 | 278 | classes, logs, time | none |
| jsrojas/ip-network-traffic-flows-labeled-with-87-apps | network flows (IPs, ports) | 500,000 | 60.5 | 809 | 14.6 | 1527 | formulas, text, classes | Avg.Bwd.Segment.Size = Bwd.Packet.Length.Mean (63.0%)<br>Avg.Fwd.Segment.Size = Fwd.Packet.Length.Mean (81.2%)<br>Bwd.Packets.s = Flow.Packets.s − Fwd.Packets.s (80.7%)<br>Fwd.Header.Length.1 = Fwd.Header.Length (99.9%)<br>Max.Packet.Length = −Bwd.Packet.Length.Min + Fwd.Packet.Length.Min + Bwd.Packet.Length.Max (52.6%, 3 patterns)<br>Subflow.Bwd.Bytes = Bwd.Packet.Length.Mean × Subflow.Bwd.Packets (63.0%) |
| sampadab17/network-intrusion-detection | network intrusion features | 25,192 | 18.1 | 229 | 0.3 | 301 | formulas, classes, logs | srv_serror_rate = rerror_rate − srv_rerror_rate + serror_rate (28.7%, 2 patterns)<br>srv_rerror_rate = 0.88 × rerror_rate + 0.01 × dst_host_srv_rerror_rate − 0.01 × dst_host_rerror_rate + 3.15 × srv_serror_rate + 0.02 × hot − 4.18 × dst_host_srv_serror_rate + 0.9 × serror_rate + 0.12 (11.7%, 6 patterns)<br>dst_host_srv_serror_rate = dst_host_srv_diff_host_rate + dst_host_serror_rate (28.7%, 6 patterns)<br>serror_rate = 0.05 × srv_serror_rate + 0.06 × dst_host_serror_rate + 0.42 × dst_host_srv_serror_rate − rerror_rate + 0.04 × dst_host_rerror_rate − 0.01 × srv_rerror_rate + 0.49 × dst_host_srv_rerror_rate + 0.47 (28.6%, 6 patterns)<br>rerror_rate = dst_host_srv_rerror_rate − serror_rate (9.8%, 6 patterns)<br>dst_host_serror_rate = dst_host_srv_serror_rate (29.8%, 6 patterns) |
| olistbr/brazilian-ecommerce | payments | 103,886 | 0.4 | 166 | 0.8 | 459 | formulas | payment_installments = 0.01 × payment_value (53.8%, 5 patterns) |
| apoorvwatsky/bank-transaction-data | bank statements (free-text details, withdrawal/deposit, balance) | 116,201 | 16.6 | 548 | failed |  | text, ledger, classes, time | none |
| shivamb/netflix-shows | catalog text (no formulas expected) | 8,807 | 21.9 | 457 | 0.6 | 380 | text, classes, time | none |

## Planted formulas and errors in real data: Moceg vs baselines

Each real table gets three planted columns: a sum, a rate that depends on a category, and a two-pattern column (80% a + b, 20% a + b − c). 1% of rows in each get an error.

| Dataset | Column | Moceg formula | Moceg all patterns | Moceg error precision / recall | z-score P / R | Isolation Forest P / R | gplearn (one formula, rows exact) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| kaggle/sf-salaries | plant_sum | yes | yes (1/1) | 100.0% / 100.0% | 1.2% / 0.5% | 1.1% / 1.1% | add(X0, X1) (99%) |
| kaggle/sf-salaries | plant_rate | yes | yes (3/3) | 100.0% / 99.9% | 1.1% / 1.0% | 0.7% / 0.8% |  |
| kaggle/sf-salaries | plant_two | yes | yes (2/2) | 100.0% / 100.0% | 1.3% / 0.5% | 1.1% / 1.1% | add(X0, X1) (80%) |
| ealaxi/paysim1 | plant_sum | yes | yes (1/1) | 100.0% / 100.0% | 1.1% / 2.4% | 1.1% / 1.1% | add(X1, X0) (99%) |
| ealaxi/paysim1 | plant_rate | yes | no (4/5) | 60.8% / 100.0% | 1.1% / 1.7% | 1.0% / 1.0% |  |
| ealaxi/paysim1 | plant_two | yes | yes (2/2) | 100.0% / 100.0% | 1.0% / 2.5% | 1.1% / 1.1% | sub(sub(sub(sub(sub(sub(sub(sub(sub(sub( (0%) |
| kyanyoga/sample-sales-data | plant_sum | yes | yes (1/1) | 100.0% / 100.0% | 0.0% / 0.0% | 0.0% / 0.0% | add(X1, X0) (99%) |
| kyanyoga/sample-sales-data | plant_rate | yes | yes (5/5) | 100.0% / 100.0% | 2.1% / 3.4% | 3.6% / 3.4% |  |
| kyanyoga/sample-sales-data | plant_two | yes | yes (2/2) | 100.0% / 100.0% | 0.0% / 0.0% | 0.0% / 0.0% | add(X1, X0) (79%) |
| vivek468/superstore-dataset-final | | fewer than 3 usable numeric columns | | | | | |
| carrie1/ecommerce-data | plant_sum | yes | yes (1/1) | 100.0% / 100.0% | 100.0% / 63.6% | 3.8% / 3.8% | add(X0, X1) (99%) |
| carrie1/ecommerce-data | plant_two | yes | yes (2/2) | 100.0% / 100.0% | 99.9% / 62.4% | 3.6% / 3.6% | add(X0, X1) (79%) |
| mlg-ulb/creditcardfraud | | fewer than 3 usable numeric columns | | | | | |
| kartik2112/fraud-detection | plant_sum | yes | yes (1/1) | 100.0% / 100.0% | 0.0% / 0.0% | 1.0% / 1.0% | add(X0, X1) (99%) |
| kartik2112/fraud-detection | plant_rate | no | no (0/5) | 1.0% / 100.0% | 9.8% / 0.7% | 0.8% / 0.9% |  |
| kartik2112/fraud-detection | plant_two | yes | no (2/2) | 100.0% / 100.0% | 0.0% / 0.0% | 2.2% / 2.2% | add(X1, X0) (79%) |
| crawford/computer-network-traffic | | fewer than 3 usable numeric columns | | | | | |
| jsrojas/ip-network-traffic-flows-labeled-with-87-apps | plant_sum | yes | yes (1/1) | 100.0% / 100.0% | 1.0% / 2.1% | 0.8% / 0.8% | add(X1, X0) (99%) |
| jsrojas/ip-network-traffic-flows-labeled-with-87-apps | plant_rate | yes | yes (2/2) | 100.0% / 96.4% | 1.0% / 2.4% | 0.9% / 1.0% |  |
| jsrojas/ip-network-traffic-flows-labeled-with-87-apps | plant_two | yes | yes (2/2) | 100.0% / 100.0% | 1.3% / 2.4% | 1.0% / 1.0% | add(X1, X0) (83%) |
| sampadab17/network-intrusion-detection | plant_sum | yes | yes (1/1) | 100.0% / 100.0% | 0.0% / 0.0% | 2.4% / 2.4% | add(X0, X1) (99%) |
| sampadab17/network-intrusion-detection | plant_rate | yes | yes (3/3) | 100.0% / 100.0% | 0.0% / 0.0% | 0.4% / 0.4% |  |
| sampadab17/network-intrusion-detection | plant_two | yes | no (2/2) | 100.0% / 95.1% | 0.0% / 0.0% | 1.6% / 1.5% | add(X0, X1) (97%) |
| olistbr/brazilian-ecommerce | plant_sum | yes | yes (1/1) | 100.0% / 100.0% | 1.7% / 2.8% | 1.7% / 1.7% | add(X0, X1) (99%) |
| olistbr/brazilian-ecommerce | plant_rate | yes | no (4/5) | 99.7% / 99.9% | 1.1% / 1.6% | 1.0% / 1.0% |  |
| olistbr/brazilian-ecommerce | plant_two | yes | yes (2/2) | 100.0% / 100.0% | 0.9% / 1.7% | 0.8% / 0.8% | add(X0, X1) (79%) |
| apoorvwatsky/bank-transaction-data | | fewer than 3 usable numeric columns | | | | | |
| shivamb/netflix-shows | | fewer than 3 usable numeric columns | | | | | |
