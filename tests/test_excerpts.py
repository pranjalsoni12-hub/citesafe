from src.excerpts import EXCERPT_BUDGET, GAP, html_to_text, select_excerpt


def filler(n, width=400):
    return [(f"Filler paragraph {i} " + "lorem ipsum dolor sit amet " * (width // 27)).strip() for i in range(n)]


def test_html_to_text_structure_and_entities():
    raw = ("<style>p{color:red}</style><script>alert(1)</script><h2>Title &amp; Bench</h2>"
           "<p>First&nbsp;para  with   spaces.</p><blockquote>Quoted &quot;text&quot;</blockquote>"
           "<p>Line<br/>break</p>")
    out = html_to_text(raw)
    assert out.splitlines() == ["Title & Bench", "First para with spaces.", 'Quoted "text"', "Line", "break"]
    assert "alert" not in out and "color" not in out
    assert html_to_text("") == "" and html_to_text(None) == ""


def test_short_text_is_returned_unchanged():
    assert select_excerpt("  short judgment  ", "claim words") == "short judgment"


def test_long_text_keeps_head_tail_and_claim_relevant_middle():
    paras = filler(60)
    paras[30] = "The court considered the quokka bail bond surety requirement in detail."
    paras[31] = "Unrelated remarks about walrus custody."
    text = "\n".join(paras)
    out = select_excerpt(text, "Held that quokka bail bond surety is required")
    assert len(out) <= EXCERPT_BUDGET
    assert paras[0] in out and paras[-1] in out           # head and tail
    assert paras[30] in out and paras[31] not in out      # relevant middle passage only
    assert GAP.strip("\n") in out                          # omissions are marked
    assert select_excerpt(text, "Held that quokka bail bond surety is required") == out  # deterministic


def test_document_order_preserved_and_passages_are_verbatim():
    paras = filler(60)
    paras[45] = "Discussion of alpha bravo charlie doctrine."
    paras[20] = "Discussion of alpha bravo charlie precedent."
    text = "\n".join(paras)
    out = select_excerpt(text, "alpha bravo charlie")
    assert out.index(paras[20]) < out.index(paras[45])
    for piece in out.split(GAP.strip("\n")):
        for line in piece.strip().splitlines():
            assert line in text


def test_budget_respected_when_many_passages_match():
    paras = [f"match keyword zebra {i} " + "x" * 700 for i in range(80)]
    out = select_excerpt("\n".join(paras), "zebra keyword match", budget=6000)
    assert len(out) <= 6000 + 2 * len(GAP)


def test_giant_single_paragraph_is_chunked_not_dropped():
    text = "word " * 20000  # 100k chars, no newlines
    out = select_excerpt(text, "anything")
    assert 0 < len(out) <= EXCERPT_BUDGET + len(GAP)
    assert out.strip().startswith("word")


# ---------- concluding-language and header handling ----------

def test_header_boilerplate_is_skipped_in_the_head():
    header = ["Equivalent citations: AIR 2014 SC 187, 2013 AIR SCW 6386, (2014) 2 SCC 1 " * 3,
              "Author: P Sathasivam", "Bench: P. Sathasivam, B.S. Chauhan"]
    body = filler(60)
    text = "\n".join(header + body)
    out = select_excerpt(text, "unrelated claim")
    assert "Equivalent citations" not in out and "Bench:" not in out
    assert body[0] in out


def test_concluding_paragraph_is_chosen_even_without_keyword_overlap():
    paras = filler(100)
    paras[93] = "In view of the above, we hold that the registration of the report is compulsory."
    paras[40] = "Digression on the history of the writ jurisdiction."
    out = select_excerpt("\n".join(paras), "completely different vocabulary xylophone")
    assert paras[93] in out and paras[40] not in out


def test_late_conclusion_outranks_an_early_one():
    paras = filler(100)
    paras[10] = "We hold that the early argument fails."
    paras[85] = "We hold that the appeal is allowed, accordingly it is disposed of."
    out = select_excerpt("\n".join(paras), "nothing relevant here", budget=2500)
    assert paras[85] in out


def test_three_letter_acronyms_in_the_claim_match():
    paras = filler(80)
    paras[30] = "The FIR must be registered whenever the information discloses a cognizable offence."
    paras[31] = "Digression about unrelated matters of limitation."
    out = select_excerpt("\n".join(paras), "Police may refuse to register an FIR")
    assert paras[30] in out and paras[31] not in out


def test_rare_claim_terms_outweigh_common_ones():
    paras = filler(80)
    for i in range(10, 70):
        paras[i] += " petitioner petitioner"           # a very common word
    paras[75] = "A quokka was mentioned once."          # the rare, distinctive word
    out = select_excerpt("\n".join(paras), "petitioner quokka", budget=3000)
    assert paras[75] in out


def test_excerpt_budget_can_be_set_by_env(monkeypatch):
    import importlib
    from src import excerpts
    monkeypatch.setenv("CITESAFE_EXCERPT_CHARS", "5000")
    assert importlib.reload(excerpts).EXCERPT_BUDGET == 5000
    monkeypatch.delenv("CITESAFE_EXCERPT_CHARS")
    assert importlib.reload(excerpts).EXCERPT_BUDGET == 8000
