# Walkthroughs on public data

Three free datasets from Kaggle, analysed from start to finish with the command line and the
Python SDK. Each page shows what Moceg finds, how to read it, and what to do next. The numbers on
the pages are real outputs of the current engine (produced by an automated run, not typed by hand).

| Walkthrough | Dataset on Kaggle | Licence | Shows |
| --- | --- | --- | --- |
| [Payroll: SF Salaries](sf-salaries.md) | [SF Salaries](https://www.kaggle.com/datasets/kaggle/sf-salaries) | CC0 1.0 (public domain) | formula discovery on pay components, cleaning of text columns, Benford on pay, classes of job titles |
| [Bank statement: Bank Transaction Data](bank-transactions.md) | [Bank Transaction Data](https://www.kaggle.com/datasets/apoorvwatsky/bank-transaction-data) | CC0 1.0 (public domain) | text fingerprints of transaction details, the running balance check, pairing money in and out, classes of parties |
| [Mobile money: PaySim](paysim.md) | [Synthetic Financial Datasets For Fraud Detection (PaySim)](https://www.kaggle.com/datasets/ealaxi/paysim1) | CC BY-SA 4.0 | several formulas in one column, balance inconsistencies, classes of accounts, what money-flow analysis needs |

The data is not included in this repository. Download it from Kaggle (a free account is needed)
in the browser, or with the [Kaggle command line](https://github.com/Kaggle/kaggle-api):

```bash
pip install kaggle                          # needs ~/.kaggle/kaggle.json or KAGGLE_USERNAME / KAGGLE_KEY
kaggle datasets download kaggle/sf-salaries --unzip -p sf-salaries
kaggle datasets download apoorvwatsky/bank-transaction-data --unzip -p bank
kaggle datasets download ealaxi/paysim1 --unzip -p paysim
```

PaySim is © its authors (E. A. Lopez-Rojas, A. Elmir and S. Axelsson, "PaySim: A financial mobile
money simulator for fraud detection", EMSS 2016) and shared under CC BY-SA 4.0; the results shown
from it are derived from that dataset under the same licence.

The same three datasets, imported into Moceg Suite with screenshots of every screen, are in the
Suite's documentation.
