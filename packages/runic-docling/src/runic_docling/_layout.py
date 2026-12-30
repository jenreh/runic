"""Map a ``DoclingDocument`` to the neutral layout."""

from __future__ import annotations

import logging
from io import BytesIO
from itertools import takewhile
from typing import TYPE_CHECKING, TypedDict

from docling_core.types.doc import (
    ContentLayer,
    DocItem,
    DocItemLabel,
    InlineGroup,
    ListItem,
    NodeItem,
    PictureItem,
    SectionHeaderItem,
    TableItem,
    TextItem,
    TitleItem,
)
from PIL import Image

from runic.rag.core.domain import DocumentLayout, LayoutItem

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator

    from docling_core.types.doc import DoclingDocument, FloatingItem, RefItem

    from runic.rag.core.domain import LayoutRole

log = logging.getLogger(__name__)

__all__ = ["document_layout"]

# The longest side of a picture in pixels.  Models make larger ones smaller anyway, and
# some refuse them.
_LONGEST_SIDE = 2048


class _Place(TypedDict, total=False):
    page: int
    bbox: tuple[float, float, float, float]


def document_layout(
    document: DoclingDocument,
    *,
    alt_texts: Collection[str] = (),
    pictures: bool = False,
) -> DocumentLayout:
    """Return the items of *document* in reading order.

    *alt_texts* are the texts of the pictures in a Markdown file.  Docling returns
    them as loose text after the picture.  With *pictures* a figure has its picture.
    """
    mapper = _Mapper(document, alt_texts, pictures=pictures)
    return DocumentLayout(
        items=list(mapper.items_below(document.body)),
        media_type=document.origin.mimetype if document.origin else None,
    )


class _Mapper:
    def __init__(
        self, document: DoclingDocument, alt_texts: Collection[str], *, pictures: bool
    ) -> None:
        self._document = document
        self._pictures = pictures
        self._alt_texts = alt_texts
        # Captions belong to their table or picture and must not appear twice.
        self._captions = {
            ref.cref
            for item in (*document.tables, *document.pictures)
            for ref in item.captions
        }

    def items_below(self, node: NodeItem, depth: int = 0) -> Iterator[LayoutItem]:
        """Yield the items of all children of *node*; *depth* is that of a list."""
        return self._items(self._resolve(node.children), depth)

    def _resolve(self, refs: Iterable[RefItem]) -> list[NodeItem]:
        nodes = (
            ref.resolve(self._document)
            for ref in refs
            if ref.cref not in self._captions
        )
        return [node for node in nodes if _is_shown(node)]

    def _items(self, nodes: list[NodeItem], depth: int) -> Iterator[LayoutItem]:
        picture: PictureItem | None = None
        for node in nodes:
            if picture is not None:
                has_alt = self._is_alt_text(node)
                yield self._figure(picture, _joined([node]) if has_alt else "")
                picture = None
                if has_alt:
                    continue
            if isinstance(node, PictureItem) and not node.captions:
                picture = node
            else:
                yield from self._item(node, depth)
        if picture is not None:
            yield self._figure(picture)

    def _item(self, node: NodeItem, depth: int) -> Iterator[LayoutItem]:
        """Yield *node* and what is below it."""
        if isinstance(node, PictureItem):
            yield self._figure(node)
            yield from self._items(self._resolve(node.footnotes), 0)
        elif isinstance(node, TableItem):
            if node.label != DocItemLabel.DOCUMENT_INDEX:
                yield self._table(node)
            yield from self._items(self._resolve(node.footnotes), 0)
        elif isinstance(node, InlineGroup):
            yield from self._sentence(node)
        elif isinstance(node, TextItem):
            yield from self._text(node, depth)
        else:
            yield from self.items_below(node, depth)

    def _text(self, node: TextItem, depth: int) -> Iterator[LayoutItem]:
        children = self._resolve(node.children)
        text = node.text
        # The text of a formatted heading or list item is in a group below it.
        if not text.strip() and children and isinstance(children[0], InlineGroup):
            text = _joined(self._resolve(children.pop(0).children))
        role = _role(node)
        if isinstance(node, ListItem):
            text = f"{'  ' * depth}{node.marker.strip() or '-'} {text.strip()}"
            depth += 1
        level = node.level if isinstance(node, SectionHeaderItem) else None
        if text.strip():
            yield LayoutItem(role=role, text=text, level=level, **self._place(node))
        yield from self._items(children, depth)

    def _sentence(self, group: InlineGroup) -> Iterator[LayoutItem]:
        """Join the pieces of a formatted sentence.

        A picture in a sentence is a part of it.  A group with nothing but pictures
        holds figures that stand side by side.
        """
        pieces = self._resolve(group.children)
        texts = [node for node in pieces if _joined([node]).strip()]
        if all(self._is_alt_text(node) for node in texts):
            figures = [node for node in pieces if not _is_blank(node)]
            yield from self._items(figures, 0)
        else:
            place = self._place(texts[0])
            yield LayoutItem(role=_role(texts[0]), text=_joined(pieces), **place)

    def _is_alt_text(self, node: NodeItem) -> bool:
        return isinstance(node, TextItem) and node.text.strip() in self._alt_texts

    def _figure(self, picture: PictureItem, alt_text: str = "") -> LayoutItem:
        meta = picture.meta
        description = meta.description if meta else None
        image = self._image(picture) if self._pictures else None
        return LayoutItem(
            role="figure",
            caption=self._caption(picture) or alt_text,
            description=description.text if description else "",
            described_by=description.created_by if description else None,
            image=image,
            image_type="image/png" if image else None,
            **self._place(picture),
        )

    def _image(self, picture: PictureItem) -> bytes | None:
        """Return the picture as PNG, or None if it is missing or broken."""
        try:
            image = picture.get_image(self._document)
            return _png(image) if image is not None else None
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            log.warning("A picture cannot be loaded: %s", exc)
            return None

    def _table(self, table: TableItem) -> LayoutItem:
        grid = table.data.grid
        headers = takewhile(lambda row: any(cell.column_header for cell in row), grid)
        return LayoutItem(
            role="table",
            caption=self._caption(table),
            rows=tuple(tuple(cell.text.strip() for cell in row) for row in grid),
            header_rows=len(list(headers)),
            **self._place(table),
        )

    def _caption(self, item: FloatingItem) -> str:
        return item.caption_text(self._document).strip()

    def _place(self, node: NodeItem) -> _Place:
        """Return the page and the position of *node*, if the file has pages."""
        if not isinstance(node, DocItem) or not node.prov:
            return {}
        place = node.prov[0]
        page = self._document.pages.get(place.page_no)
        if page is None or not (page.size.width and page.size.height):
            return {"page": place.page_no}
        box = place.bbox.to_top_left_origin(page.size.height).normalized(page.size)
        edges = (box.l, box.t, box.r, box.b)
        left, top, right, bottom = (min(max(edge, 0.0), 1.0) for edge in edges)
        return {"page": place.page_no, "bbox": (left, top, right, bottom)}


def _joined(nodes: Iterable[NodeItem]) -> str:
    """Join pieces of text, which keep the spaces around them."""
    return "".join(node.text for node in nodes if isinstance(node, TextItem))


def _is_shown(node: NodeItem) -> bool:
    """Return whether *node* is a part of the text or a running head.

    The words of a page header get a role of their own.  Its tables and pictures, e.g. a
    logo, have none, so they would look like a part of the section.
    """
    if isinstance(node, (PictureItem, TableItem)):
        return node.content_layer == ContentLayer.BODY
    return node.content_layer in {ContentLayer.BODY, ContentLayer.FURNITURE}


def _is_blank(node: NodeItem) -> bool:
    return isinstance(node, TextItem) and not node.text.strip()


def _role(node: NodeItem) -> LayoutRole:
    if node.content_layer == ContentLayer.FURNITURE:
        is_footer = getattr(node, "label", None) == DocItemLabel.PAGE_FOOTER
        return "page_footer" if is_footer else "page_header"
    if isinstance(node, TitleItem):
        return "title"
    if isinstance(node, SectionHeaderItem):
        return "heading"
    if isinstance(node, ListItem):
        return "list"
    is_caption = getattr(node, "label", None) == DocItemLabel.CAPTION
    return "caption" if is_caption else "paragraph"


def _png(image: Image.Image) -> bytes:
    # PNG has no CMYK, and a palette cannot be scaled well.
    small = image.convert("RGBA" if image.has_transparency_data else "RGB")
    small.thumbnail((_LONGEST_SIDE, _LONGEST_SIDE))
    file = BytesIO()
    small.save(file, format="PNG")
    return file.getvalue()
