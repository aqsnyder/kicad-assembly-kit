# Contributing

Bug reports and fixes are welcome. Please open an issue first for anything larger than a fix, so we can agree on the
approach.

## Development setup

```bash
git clone https://github.com/aqsnyder/kicad-assembly-kit
cd kicad-assembly-kit
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[test]"
```

KiCad (9, 10 or 11) is needed only for `tests/test_kicad.py` and for running `kicad-order-sheet` on a real project.

## Tests

```bash
python -m pytest -rs
```

- `tests/test_example.py` runs both tools on the example project (`examples/project`) and compares what they write,
  byte for byte, with the files committed beside it. The order sheet gets the example's netlist from
  `tests/data/demo_netlist.xml` there, so no KiCad is needed.
- `tests/test_assembly.py`, `tests/test_order_sheet.py` and `tests/test_schematic.py` use small synthetic projects that
  `tests/_util.py` writes as text. They hold only what the tools read, and no KiCad opens them there.
- `tests/test_part_lookup.py` puts a made-up DigiKey in place of the real one, with the fields of its published
  Product Information V4 description. No test uses the network or a key.
- `tests/test_docs.py` checks the README against the tools' own text: every setting, every option, the output it
  quotes and the JSON it shows from the example. When a message changes, run the example again and paste the real
  output. It also checks that the newest release heading in `CHANGELOG.md` is the package's `__version__`.
- `tests/test_kicad.py` runs the order sheet on the example through a real `kicad-cli`, checks that the netlist in
  `tests/data` is still what `kicad-cli` exports, that the example saved by this KiCad gives the same drawings, and that
  the order sheet stops at a sheet this KiCad cannot read. It skips itself, with the reason, when no KiCad 9 or newer is
  found; set `KAK_SKIP_INTEGRATION=1` to skip it on purpose, or `KAK_REQUIRE_KICAD=1` to have it fail instead of skipping.
- To make sure no KiCad is found (as on CI), point `KICAD_CLI` at a file that does not exist:

  ```bash
  KICAD_CLI=/nonexistent/kicad-cli python -m pytest -rs
  ```

CI (`.github/workflows/tests.yml`) runs the suite on Ubuntu and Windows with Python 3.9, 3.12 and 3.14, and once more
inside KiCad's own images for 9.0, 10.0 and 11.0.0 RC1, where no test may skip for want of KiCad.

## After a change that alters the outputs

The example's outputs are committed, so a change to a drawing or a list shows up in review as a diff of those files.
From `examples/project`:

```bash
kicad-assembly hw/demo
kicad-order-sheet --no-xlsx          # needs KiCad 9, 10 or 11
```

Then look at the drawings before committing them. If the example's schematic changed, also run
`python tests/make_netlist_fixture.py` (from the top folder, with KiCad 9, 10 or 11).

The example is stored in KiCad 9's format, so that all three open it. A newer KiCad saves it in its own: after a change
made there, KiCad 11 writes it back with `kicad-cli sch downgrade --target 9.0 -o <new folder> demo.kicad_sch` and
`kicad-cli pcb downgrade --target 9.0 -o <new file> demo.kicad_pcb`.

## Style

- Python 3.9 compatible. `kicad-assembly` uses the standard library only; `openpyxl` is imported only where the
  workbook is written.
- Keep lines to about 120 characters and follow the surrounding code.
- Messages say what is wrong and what to do about it, in plain words. An error is one line.
- Outputs stay reproducible: no dates, local paths, user names or random ordering in anything the tools write, and
  LF line ends.
- No project's own names, paths or wording in the code. What differs from project to project is a setting or an
  argument with a neutral default.
- Keep text files LF (`.gitattributes` enforces it).

## Pull requests

- One topic per pull request, with a test for every behaviour change.
- Update `README.md` and `CHANGELOG.md` (under *Unreleased*) in the same pull request.
- Make sure `python -m pytest` passes without KiCad; if you have KiCad 9 or newer, run it once with KiCad too.
