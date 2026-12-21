"""Convert a help-center article body (HTML) to clean Markdown."""

import re
from html import unescape
from urllib.parse import unquote

from bs4 import BeautifulSoup, Comment
from markdownify import ATX, BACKSLASH, MarkdownConverter

HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
INLINE_STYLES = ["strong", "b", "em", "i"]
STANDARD_TAGS = set(
    """a abbr article aside b blockquote br caption cite code col colgroup dd del
    details div dl dt em figcaption figure font footer h1 h2 h3 h4 h5 h6 header hr i
    iframe img ins kbd li main mark ol p pre q s samp section small source span strike
    strong sub summary sup table tbody td tfoot th thead time tr tt u ul var video wbr
    audio center input""".split()
)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
CELL_BREAK = "\ue000"  # placeholder for <br> in table cells, replaced in _tidy
# The promotional sentence that opens many closing paragraphs.
ADVERT = re.compile(r"OptiSigns is (?:the|a) leader in \[digital signage software\]\([^)]*\)\.\s*")


class _Converter(MarkdownConverter):
    def convert_a(self, el, text, parent_tags):
        if not el.get("href"):
            anchor = f'<a id="{el["id"]}"></a>' if el.get("id") else ""
            return anchor + text
        return super().convert_a(el, text, parent_tags)

    def escape(self, text, parent_tags):
        # Otherwise literal text such as "<your name>" would render as a hidden tag.
        text = super().escape(text, parent_tags)
        return re.sub(r"<(?=[A-Za-z/!])", r"\\<", text)


def html_to_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    _remove_junk(soup)
    _restore_placeholders(soup)
    _remove_related_articles(soup)
    _normalize_anchors(soup)
    _embeds_to_links(soup)
    _fix_email_links(soup)
    _callouts_to_blockquotes(soup)
    _flatten_table_cells(soup)
    _clean_inline_styles(soup)
    _clean_line_breaks(soup)
    _remove_empty_blocks(soup)

    markdown = _Converter(
        heading_style=ATX,
        bullets="-",
        newline_style=BACKSLASH,
        escape_underscores=False,
        table_infer_header=True,
        keep_inline_images_in=["td", "th", *HEADINGS],
    ).convert_soup(soup)
    return _tidy(ADVERT.sub("", markdown))


def _remove_junk(soup):
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in soup(["script", "style", "noscript", "nav", "form", "button", "svg"]):
        tag.decompose()


def _restore_placeholders(soup):
    """Turn "<your name>", which the parser reads as a tag, back into text."""
    for tag in soup.find_all(lambda t: t.name not in STANDARD_TAGS):
        words = " ".join([tag.name, *tag.attrs])
        tag.insert_before(f"<{words}>")
        tag.unwrap()


def _remove_related_articles(soup):
    """Drop the "Related Articles" link list: it is navigation, not content."""
    for heading in soup(HEADINGS):
        if heading.get_text(strip=True).lower() != "related articles":
            continue
        # The list may follow one introductory paragraph.
        blocks = heading.find_next_siblings(limit=2)
        if blocks and blocks[0].name in ("ul", "ol"):
            blocks = blocks[:1]
        elif [block.name for block in blocks] not in (["p", "ul"], ["p", "ol"]):
            continue
        for block in [heading, *blocks]:
            block.decompose()

    for link in soup("a", href=re.compile(r"^#related-?articles$", re.I)):
        item = link.find_parent("li")
        if item and item.get_text(strip=True) == link.get_text(strip=True):
            item.decompose()


def _anchor_key(name):
    """Links and anchors may be encoded differently, so compare them decoded."""
    return unquote(unescape(name))


def _normalize_anchors(soup):
    """Keep only the anchors that in-page links point to, so "#section" still works."""
    fragments = {}
    for link in soup("a", href=re.compile("^#.")):
        fragment = link["href"][1:]
        fragments.setdefault(_anchor_key(fragment), fragment)

    for tag in soup.find_all(True):
        name = tag.get("id") or (tag.get("name") if tag.name == "a" else None)
        fragment = fragments.pop(_anchor_key(name), None) if name else None
        if tag.name == "a" and tag.get("href") is None:
            if fragment:
                tag["id"] = fragment
            else:
                tag.unwrap()
        elif fragment:
            tag.insert_before(soup.new_tag("a", id=fragment))


def _embeds_to_links(soup):
    for tag in soup(["iframe", "video", "audio"]):
        source = tag.find("source")
        url = tag.get("src") or (source.get("src") if source else None)
        if not url:
            tag.decompose()
            continue
        if url.startswith("//"):
            url = "https:" + url
        label = "Embedded content" if tag.name == "iframe" else tag.name.capitalize()
        if re.search(r"youtu\.?be|vimeo|wistia|loom", url):
            label = "Video"
        link = soup.new_tag("a", href=url)
        link.string = f"{label}: {tag['title']}" if tag.get("title") else label
        paragraph = soup.new_tag("p")
        paragraph.append(link)
        tag.replace_with(paragraph)


def _fix_email_links(soup):
    for link in soup("a", href=True):
        if EMAIL.fullmatch(link["href"].strip()):
            link["href"] = "mailto:" + link["href"].strip()


def _callouts_to_blockquotes(soup):
    """One-column tables are used as NOTE boxes, so they become blockquotes."""
    for table in soup("table"):
        rows = [row(["td", "th"], recursive=False) for row in table("tr")]
        if any(len(cells) > 1 for cells in rows):
            continue
        quote = soup.new_tag("blockquote")
        for cell in (cells[0] for cells in rows if cells):
            cell.name = "div"
            cell.attrs = {}
            quote.append(cell.extract())
        table.replace_with(quote)


def _flatten_table_cells(soup):
    """Markdown table cells hold one line, so join lists and paragraphs with <br>."""
    for cell in soup(["td", "th"]):
        for text in cell.find_all(string=lambda s: "|" in s):
            text.replace_with(text.replace("|", r"\|"))
        for item in cell("li"):
            item.insert(0, "• ")
        for block in cell(["ul", "ol", "li", "p", "div", "figure", *HEADINGS]):
            block.insert_before(CELL_BREAK)
            block.insert_after(CELL_BREAK)
            block.unwrap()
        for br in cell("br"):
            br.replace_with(CELL_BREAK)


def _clean_inline_styles(soup):
    for heading in soup(HEADINGS):
        for tag in heading(["strong", "b"]):
            tag.unwrap()
    for tag in soup(["span", "font", "u"]):
        tag.unwrap()
    for tag in soup(INLINE_STYLES):
        for nested in tag(tag.name):
            nested.unwrap()
    soup.smooth()
    # "<b>a</b><b>b</b>" would give the broken Markdown "**a****b**".
    for tag in soup(INLINE_STYLES):
        while tag.next_sibling is not None and tag.next_sibling.name == tag.name:
            tag.extend(list(tag.next_sibling.contents))
            tag.next_sibling.extract()


def _clean_line_breaks(soup):
    def is_last(tag):
        return all(s.name is None and not s.strip() for s in tag.next_siblings)

    for br in soup.select("pre br"):
        br.replace_with("\n")
    for br in reversed(soup("br")):
        # A break just inside the end of bold text would split the "**" markers.
        while br.parent.name in INLINE_STYLES and is_last(br):
            br.parent.insert_after(br)
        if is_last(br):
            br.decompose()


def _remove_empty_blocks(soup):
    blocks = ["p", "li", "ul", "ol", "blockquote", "a", *HEADINGS, *INLINE_STYLES]
    for tag in reversed(soup(blocks)):
        if tag.name == "a" and not tag.get("href"):
            continue
        if tag.get_text(strip=True) or tag.find(["img", "a", "hr"]):
            continue
        if tag.name in INLINE_STYLES:
            tag.replace_with(" ")  # keep the words on either side separated
        else:
            tag.decompose()


def _tidy(markdown: str) -> str:
    markdown = re.sub(r"[\u200b\u200c\u2060\ufeff]", "", markdown.replace("\u00a0", " "))
    markdown = re.sub(rf"\|[ {CELL_BREAK}]*{CELL_BREAK} *", "| ", markdown)
    markdown = re.sub(rf" *{CELL_BREAK}[ {CELL_BREAK}]*\|", " |", markdown)
    markdown = re.sub(rf" *{CELL_BREAK}[ {CELL_BREAK}]*", "<br>", markdown)

    lines, in_code = [], False
    for line in markdown.splitlines():
        line = line.rstrip()
        if re.match(r"[\s>]*```", line):
            in_code = not in_code
        if not in_code and not line and (not lines or not lines[-1]):
            continue  # collapse repeated blank lines, but never inside code
        lines.append(line)

    # Rules only separated sections, so drop repeated and trailing ones.
    text = "\n".join(lines).strip()
    text = re.sub(r"(?:^---\n+)+(?=---$)", "", text, flags=re.M)
    return re.sub(r"(?:\s*\n---)+$", "", text).strip()