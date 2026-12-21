import pytest

from pipeline.html_to_markdown import html_to_markdown as convert


def test_headings_lose_redundant_bold():
    assert convert("<h2><strong>Set up</strong></h2><p>Text</p>") == "## Set up\n\nText"


def test_code_block_is_kept_verbatim():
    html = "<pre><code class='language-auto'>a_b *.x.com\n\n\n  &lt;tag&gt;\n</code></pre>"
    assert convert(html) == "```\na_b *.x.com\n\n\n  <tag>\n```"


def test_relative_and_in_page_links_are_unchanged():
    html = '<p><a href="/hc/articles/1">one</a> <a href="#Step2">two</a></p><p><a name="Step2"></a></p><h2>Step 2</h2>'
    assert convert(html) == '[one](/hc/articles/1) [two](#Step2)\n\n<a id="Step2"></a>\n\n## Step 2'


def test_encoded_anchor_still_matches_its_link():
    html = '<p><a href="#Step%202">go</a></p><p><a name="Step%202"></a></p><h2>Step 2</h2>'
    assert '<a id="Step%202"></a>' in convert(html)


def test_heading_id_is_kept_only_when_linked():
    result = convert('<p><a href="#used">go</a></p><h2 id="used">A</h2><h2 id="unused">B</h2>')
    assert '<a id="used"></a>' in result
    assert "unused" not in result


def test_single_column_table_becomes_blockquote():
    html = "<table><tr><td><strong>NOTE</strong></td></tr><tr><td>Be careful.</td></tr></table>"
    assert convert(html) == "> **NOTE**\n>\n> Be careful."


def test_data_table_keeps_lists_and_pipes_in_one_row():
    html = (
        "<table><tr><th>Plan</th><th>Has</th></tr>"
        "<tr><td>Pro</td><td><ul><li>x</li><li>y</li></ul></td></tr>"
        "<tr><td>Free</td><td><code>a|b</code></td></tr></table>"
    )
    assert convert(html).splitlines() == [
        "| Plan | Has |",
        "| --- | --- |",
        "| Pro | • x<br>• y |",
        r"| Free | `a\|b` |",
    ]


@pytest.mark.parametrize("intro", ["", "<p>Explore more:</p>"])
def test_related_articles_are_removed_but_later_text_stays(intro):
    html = (
        '<ul><li><a href="#Use">Use</a></li><li><a href="#RelatedArticles">Related Articles</a></li></ul>'
        f'<h2>Related Articles</h2>{intro}<ul><li><a href="/x">Other</a></li></ul><h3>All done</h3>'
    )
    assert convert(html) == "- [Use](#Use)\n\n### All done"


def test_advert_is_removed_but_support_contact_stays():
    html = (
        '<p>OptiSigns is the leader in <a href="https://h.example/">digital signage software</a>. '
        "If you have questions, contact support.</p>"
    )
    assert convert(html) == "If you have questions, contact support."


def test_embedded_video_becomes_link():
    html = '<iframe src="//www.youtube.com/embed/abc"></iframe>'
    assert convert(html) == "[Video](https://www.youtube.com/embed/abc)"


def test_bare_email_link_is_repaired():
    assert convert('<a href="help@example.com">Email us</a>') == "[Email us](mailto:help@example.com)"


def test_placeholder_parsed_as_tag_is_restored():
    assert convert('<p>Authorized as <your name="name"></your>.</p>') == r"Authorized as \<your name>."


@pytest.mark.parametrize(
    "html",
    ["<strong>Files</strong><strong>/Assets</strong>", "<strong><strong>Files/Assets</strong></strong>"],
)
def test_adjacent_and_nested_bold_are_merged(html):
    assert convert(f"<p>{html}</p>") == "**Files/Assets**"


def test_scripts_styles_and_empty_blocks_are_removed():
    assert convert("<style>x{}</style><script>x()</script><p>&nbsp;</p><h2> </h2><p>Hi</p><hr>") == "Hi"
