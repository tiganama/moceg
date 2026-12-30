# Contributing

Bug reports and ideas are welcome from everyone. Pull requests are currently limited to collaborators, so please open an issue to suggest a change.

**Reporting a bug.** Open an issue with the version (`moceg --version`), what you ran and what you expected. Never
attach real client or personal data: a few made-up rows that show the problem are better. Report security problems
privately, as described in [SECURITY.md](SECURITY.md).

**Changing the code.**

```bash
pip install -e ".[excel,dev]"
python -m pytest -q
```

* Every change needs a test. `tests/synth.py` makes data with known answers.
* Results must be the same on every run and every machine: no unseeded randomness, no dependence on threads.
* The engine never uses the network, and never calls an AI model. `tests/test_offline.py` checks the first.
* Names in `tests/test_public_api.py` are used by other programs. Add arguments at the end, with a default.
* New dependencies need a good reason, and a licence that allows free redistribution.

By contributing, you agree that your work is published under the [MIT licence](LICENSE) of this project.

The commercial Moceg Suite is a separate product with its own private code. Screens and reports belong there.
