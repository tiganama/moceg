# Security

Please report a security problem privately, not in a public issue: on GitHub, open the **Security** tab of this
repository and choose **Report a vulnerability**. Fixes go into the latest version.

What the engine promises, and what counts as a security problem if it breaks:

* it makes no network connections, and sends no usage data;
* a formula given to `compile_formula`, `check_formula` or `moceg check` cannot read other files, run other SQL or
  run code;
* opening a data file cannot run code.

`Dataset.sql` and `Dataset.add_column` accept any SQL by design. Do not pass them text from people you do not trust.
