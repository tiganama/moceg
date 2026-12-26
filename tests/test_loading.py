"""Loading files: no row may be lost silently."""


def test_csv_keeps_rows_whose_values_do_not_fit_the_guessed_type(tmp_path):
    # Types are guessed from the first 20,000 lines; a later "Not Provided" in a number column must not drop the row.
    p = tmp_path / "pay.csv"
    with open(p, "w") as fh:
        fh.write("Id,BasePay\n")
        for i in range(30000):
            fh.write(f"{i},{'Not Provided' if i in (25000, 26000) else i * 1.5}\n")
    from moceg import open_dataset
    from moceg.analyze import analyze
    ds = open_dataset(p)
    assert ds.n_rows == 30000
    assert ds.types["BasePay"] == "DOUBLE"
    assert ds.scalar("SELECT count(*) FROM clean WHERE BasePay IS NULL") == 2
    rep = analyze(p, dataset=ds)
    assert rep["rows"] == 30000 and any("BasePay" in n for n in rep["load_notes"])


def test_file_with_its_own_row_number_column(tmp_path):
    # An export from Moceg has a __row column; loading it again must not clash with Moceg's own.
    import pandas as pd
    from moceg import analyze
    p = tmp_path / "exported.csv"
    pd.DataFrame({"__row": [5, 9, 12] * 10, "a": range(30), "b": range(30)}).to_csv(p, index=False)
    rep = analyze(p)
    assert "__row_in_file" in [c["name"] for c in rep["profile"]]
