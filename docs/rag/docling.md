# Reading documents

`ingest_document()` reads a file with [Docling](https://github.com/docling-project/docling). Docling finds the headings, lists, tables and figures in a file, also in a PDF. So every chunk knows its chapter and its page, and a table keeps its rows.

Docling comes with the package `runic-docling`. Install it next to `runic-rag`, and runic
uses it by itself:

```bash
uv add runic-docling
```

Without a reader, runic reads `.txt` files and texts that you pass in. Every other file,
Markdown too, raises a `ReadingError`.

```python
from runic.rag import GraphRAG, RagSettings

rag = GraphRAG.with_defaults(settings=RagSettings())
rag.bootstrap_schema()
report = rag.ingest_document("manual.pdf")
```

Another service can read the files in place of Docling. See [Example: a reader for a cloud service](./custom-ports.md#example-a-reader-for-a-cloud-service).

## File types

| Type | Files | Needs a model |
| --- | --- | --- |
| PDF | `.pdf` | yes |
| Office | `.docx`, `.pptx`, `.xlsx` | no |
| Web and markup | `.html`, `.htm`, `.md`, `.markdown`, `.adoc`, `.asciidoc`, `.epub` | no |
| Pictures and scans | `.png`, `.jpg`, `.jpeg`, `.tiff`, `.bmp` | yes, and [text recognition](#scans-and-pictures) |
| Plain text | `.txt`, and with `runic-docling` every other file | no, runic reads it without Docling |

A file of an unknown type must be UTF-8 text. If it is not, `ingest_document()` raises a `ReadingError`.

Docling loads when you read the first file. This takes several seconds. `import runic.rag`, a question and `ingest_text()` do not load it.

## From a file to blocks

Reading has two steps. First the reader says what it found, as a list of neutral items such as a heading or a table. Then runic applies the same rules to the items of every reader:

- Running heads, page numbers and the table of contents are left out, also the tables and pictures in a page header or footer, e.g. a logo.
- A signal word such as "WARNING" is not a heading. In a file with pages, a whole sentence in bold is not a heading either.
- If a heading has no level, its number shows the level, e.g. "4.2" is below "4".
- The caption of a table or figure is searchable text. If the reader found no caption, runic uses a line beside it that begins with a word such as "Table 1:".
- The items of a list stay together.
- A table can continue on the next page without its header. runic then repeats the caption and the header there, if both parts have the same number of columns.
- The first title names the document. Without a title, the name of the file does.

The result is a [`ParsedDocument`](./api.md#parseddocument-and-block). It has one block for each heading, paragraph, list, table and figure, and each block knows the headings above it and its page. You can look at it without a database:

```python
from runic.rag.adapters.documents import read_document

document = read_document("manual.pdf")
for block in document.blocks:
    print(block.page, block.kind, block.headings, block.caption or block.text[:60])
```

Text inside a picture, such as the labels in a drawing, is not read. A model can [describe the pictures](#descriptions-of-pictures). runic does not load pictures that a file only links to.

## Settings

The settings of Docling have the prefix `RUNIC_DOCLING_` in the environment or in `.env`. An
[appkit application](./configuration.md#in-an-appkit-application) can hold `DoclingSettings` as a
section of its configuration instead.

| Variable | Meaning | Default |
| --- | --- | --- |
| `RUNIC_DOCLING_MODE` | `local` runs Docling in your process. `server` sends the files to `docling-serve`. | `local` |
| `RUNIC_DOCLING_OCR` | Recognize text in scans and pictures. | `false` |
| `RUNIC_DOCLING_PICTURES` | Return the pictures of a file. runic turns it on itself if it [describes pictures](#descriptions-of-pictures). | `false` |
| `RUNIC_DOCLING_PAGE_RANGE` | The first and the last page to read as a JSON list, e.g. `[1, 8]`. | all pages |
| `RUNIC_DOCLING_SERVER_URL` | The address of `docling-serve`, e.g. `http://localhost:5001`. | none |
| `RUNIC_DOCLING_API_KEY` | The key for the server. It is sent in the header `X-Api-Key`. | none |
| `RUNIC_DOCLING_TIMEOUT` | The longest wait for the server in seconds. | `120` |

You can also set them in code and pass the reader:

```python
from runic.rag import GraphRAG, RagSettings
from runic_docling import DoclingReader, DoclingSettings

reader = DoclingReader(DoclingSettings(page_range=(1, 8)))
rag = GraphRAG.with_defaults(settings=RagSettings(), reader=reader)
```

`page_range` is useful to try a large PDF with only a few model calls. If you change the range later, runic sees a changed text and replaces the old chunks of this file.

### Scans and pictures

Text recognition is slow, so it is off by default. Turn it on with `RUNIC_DOCLING_OCR=true` if your files are scans or pictures. Without it, a scanned page has no text.

### Descriptions of pictures

A search finds a figure by its caption. A chat model can also describe what the picture shows. This is off by default, because it costs money and sends the pictures to the provider of the model. Turn it on with a variable or in code:

```bash
export RUNIC_RAG_FIGURES__DESCRIBE=true
```

```python
from runic.rag import GraphRAG, RagSettings

rag = GraphRAG.with_defaults(settings=RagSettings(figures={"describe": True}))
```

- The model in `RUNIC_RAG_LLM__MODEL` must be able to read pictures. To use another one, pass `describer=PydanticAIFigureDescriber(other_settings)` to `with_defaults()`.
- The model gets the picture, its caption and the headings above it. Each picture is one request, which counts for the [limits](./configuration.md#cost-budget). Equal pictures with the same caption and headings are described once, and the cache keeps the descriptions.
- If the reader already returns a description, e.g. from a model of Docling, runic uses that text and asks no model.
- The description stands in the chunk of the figure behind the words `[Description by a model]`. The `ContentElement` has it in `description`, and `described_by` names the model.
- No entity and no relation comes from a description. The model that reads the facts only gets the caption, so a mistake in a description never looks like a fact from the document. A [complete list](./retrieval.md#auto-and-list-with-an-ontology-file) takes no entry from a description either.
- If a picture cannot be described, the ingestion goes on, and `report.left_out` names the picture and the reason. If the document has no other text and is already in the graph, the stored version stays and `report.old_version_kept` is `True`. A wrong key or an unknown model stops it with a `ConfigError`.
- The pictures are never stored in the graph. The [cache](#files-are-read-once) holds them as a part of what the reader found.

With descriptions turned on, the Docling reader that runic creates returns the pictures. If you pass a reader of your own settings, turn it on there too with `DoclingSettings(pictures=True)`. Another service can describe the pictures through the port [`FigureDescriber`](./api.md#ports).

A figure without a caption and without a description has no text that a search could find. It is stored as an element without a chunk, and `report.left_out` lists it with the reason `figure without a searchable text`.

## Models for PDF files

Docling needs its own models for PDF files and pictures. It downloads them from Hugging Face when you read the first PDF. After that, your files stay on your machine in the mode `local`.

For a machine without a network connection, download the models before and name their folder:

```bash
docling-tools models download --output-dir ./docling-models
```

```bash
export DOCLING_ARTIFACTS_PATH=./docling-models
```

On Linux, Docling installs `torch` with the libraries for NVIDIA graphics cards, which take several gigabytes. If you do not need them, install the CPU build of `torch` and `torchvision` from the [index of PyTorch](https://docs.astral.sh/uv/guides/integration/pytorch/).

## Use a server

With `docling-serve`, one machine reads the files for many applications. Start it, for example, with Docker:

```bash
docker run -p 127.0.0.1:5001:5001 quay.io/docling-project/docling-serve:latest
```

```bash
export RUNIC_DOCLING_MODE=server
export RUNIC_DOCLING_SERVER_URL=http://localhost:5001
```

runic sends the file to `/v1/convert/file` and gets the whole document as JSON. The options `ocr`, `pictures` and `page_range` work as in the mode `local`. runic refuses to send an API key over plain HTTP to another machine, so use an `https` address there.

## Files are read once

runic keeps what the reader found in the folder `RUNIC_RAG_CACHE_DIR`. An unchanged file is not read again. runic reads it again if one of these things changes:

- the content of the file
- the reader or its settings
- the version of Docling

If the new result is the same, the graph does not change and no text model is called.

## Errors

Every failure is a `ReadingError` with the name of the file and the reason, also if the file does not exist. A PDF with a broken page is a failure too. runic then stores nothing, so you do not miss a page without noticing it. The version of the document that is already in the graph stays.

```python
from runic.rag import ReadingError

try:
    rag.ingest_document("broken.pdf")
except ReadingError as error:
    print(error)
```

## Next steps

- [Ingesting documents](./ingestion.md) explains how the blocks become chunks, entities and relations.
- [Writing custom ports](./custom-ports.md) shows how to add another reader.
- [Upgrading](../upgrading.md#after-0110-graph-rag-comes-in-separate-packages) lists what to change if you used the add-on `runic-rag-docling`.
