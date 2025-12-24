# unredact

A tool to unredact bad PDF redactions. It overlays the original text on top of the black boxes
for easy auditing.

Use responsibly, for auditing purposes only.

## Limitations

It can only unredact bad redactions (black boxes overlaid on top of selectable text) detectable
by the awesome [x-ray library](https://github.com/freelawproject/x-ray) we use underneath (kudos!).

## How to use

Install `uv`:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### Batch processing

Point it to a folder full of PDFs and you'll get a sibling folder suffixed "_unredacted"
with only the PDFs that were successfully unredacted, or you can point it to an outputfolder of your choice.

```
uv run python main.py ~/some/folder/with/pdfs
uv run python main.py ~/some/folder/with/pdfs ~/my/output/folder

```

### Single PDF

```
uv run python main.py ~/some/file.pdf
open ~/some/file.unredacted.pdf

```
