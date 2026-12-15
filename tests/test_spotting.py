"""The `spotting` reading format of specs/eval-model-servers (SC-12 – SC-18). Today this file holds SL-02: the parser (SC-14, SC-13.4) and its box geometry (SC-15, parser half).

The replies are the FX-SPOT files of tests/eval_model_servers_data/spotting/, read as bytes (they hold CR, LF and `<|...|>` control markers that must reach the parser untouched).
Nothing here starts a server or reads any document outside the repository: the receipts are the synthetic layouts of `evals/receipt_layouts`.
"""

import json
from pathlib import Path

import pytest

from evals import receipt_layouts
from home_manager.documents.format_parsers import (BLANK_RESPONSE, FORMAT_PARSERS, SPOTTING_NO_LOCATION, FormatError, ImageFrame, parse_reply)
from home_manager.documents.vision_layout import NO_POSITION, usable
from home_manager.models.vision import READING_FORMATS

import eval_server_fixtures as esf
from model_server import spans_answer

DATA = Path(__file__).parent / "eval_model_servers_data" / "spotting"
PARSER = FORMAT_PARSERS["spotting"]
MARKER = "PRIVATE-SL02-1"  # FX-MARK: seeded into texts that must never come back in a message


def reply(name):
    """An FX-SPOT reply, byte for byte."""
    return (DATA / f"{name}.txt").read_bytes().decode("utf-8")


def main(text):
    return parse_reply("spotting", "main", text)


def rows_of(parsed):
    return [[cell["text"] for cell in row["cells"]] for row in parsed.rows]


def pieces_of(parsed):
    return [(span["text"], span["box"], span["handwritten"]) for span in parsed.spans]


TWO_ROW_BOXES = [[50, 100, 400, 130], [800, 102, 900, 128], [50, 200, 160, 230], [800, 200, 900, 230]]
TWO_ROW_TEXTS = ["Bottled Water", "2.50", "Total", "2.50"]
TWO_ROWS = [(text, box, False) for text, box in zip(TWO_ROW_TEXTS, TWO_ROW_BOXES)]


# --- The FX-SPOT files are the fixture's own replies --------------------------------------------------------------------------------------------------------------

def test_sc14_the_fx_spot_files_are_what_the_fixture_writes():
    assert reply("two-rows") == esf.spotting_answer(esf.TWO_ROWS)
    assert reply("annotated") == esf.spotting_answer(esf.TWO_ROWS, "annotated")
    assert reply("markers") == esf.spotting_answer(esf.TWO_ROWS, "markers")
    assert reply("crlf").startswith("Bottled\r\nWater<|LOC_50|>") and reply("blank") == "" and "<|LOC_" not in reply("no-loc")
    assert reply("begin-end") == "Bottled Water 2.50<|LOC_BEGIN|><|LOC_END|>" and reply("markers").endswith("</s>")


# --- SC-14: the spotting parser, unit level -----------------------------------------------------------------------------------------------------------------------

def test_sc14_1_the_parser_and_the_format_are_named_and_versioned():
    assert (PARSER.NAME, PARSER.VERSION) == ("spotting-parser", "spotting-parser-1")
    assert READING_FORMATS.get("spotting") in (None, "receipt-vision-spotting-1")  # the reader's own entry is SL-03's; if it is there it has this version


def test_sc14_2_two_rows_give_four_pieces_with_enclosing_boxes_and_two_rows():
    parsed = main(reply("two-rows"))
    assert pieces_of(parsed) == TWO_ROWS
    assert rows_of(parsed) == [["Bottled Water", "2.50"], ["Total", "2.50"]]
    assert [text for text, _ in parsed.lines] == ["Bottled Water 2.50", "Total 2.50"]


def test_sc14_3_the_rows_equal_those_of_spans_for_the_same_texts_and_boxes():
    spans = parse_reply("spans", "main", json.dumps(spans_answer(list(zip(TWO_ROW_TEXTS, TWO_ROW_BOXES)))))
    spotting = main(reply("two-rows"))
    assert (spotting.lines, spotting.rows, spotting.notes) == (spans.lines, spans.rows, spans.notes)
    assert spotting.spans == spans.spans  # the same texts, boxes and handwritten flags
    assert [(line.text, line.indent) for line in PARSER(reply("two-rows")).lines] == [(line.text, line.indent) for line in FORMAT_PARSERS["spans"](json.dumps(spans_answer(
        list(zip(TWO_ROW_TEXTS, TWO_ROW_BOXES))))).lines]


def test_sc14_4_a_tilted_quad_gives_its_enclosing_box():
    assert pieces_of(main(reply("tilted"))) == [("Total", [100, 180, 305, 250], False)]


def test_sc14_5_seven_tokens_gives_an_unusable_piece_on_a_row_of_its_own_and_a_note():
    parsed = main(reply("seven-tokens"))
    assert [(text, box) for text, box, _ in pieces_of(parsed)] == [("Bottled Water", [50, 100, 400, 130]), ("2.50", [800, 102, 900, 128]), ("Tip", None),
                                                                     ("Total", [50, 200, 160, 230]), ("2.50", [800, 200, 900, 230])]
    assert rows_of(parsed) == [["Bottled Water", "2.50"], ["Tip"], ["Total", "2.50"]]  # Tip follows the piece before it in the reply
    assert any("no usable position" in note for note in parsed.notes) and NO_POSITION not in parsed.notes


def test_sc14_5_each_bad_token_group_is_kept_with_an_unusable_box():
    parsed = main(reply("bad-tokens"))  # two-rows, then a piece with nine tokens, one with the value 1001, one with a non-integer token
    assert pieces_of(parsed)[:4] == TWO_ROWS
    assert [(text, box) for text, box, _ in pieces_of(parsed)[4:]] == [("Nine", None), ("Over", None), ("Word", None)]
    assert rows_of(parsed) == [["Bottled Water", "2.50"], ["Total", "2.50"], ["Nine"], ["Over"], ["Word"]]
    assert any("3 text pieces had no usable position" in note for note in parsed.notes)


def test_sc14_5_a_zero_area_quad_is_kept_and_unusable():
    parsed = main(reply("zero-area"))
    void = pieces_of(parsed)[4]
    assert void[0] == "Void" and void[1] == [300, 300, 300, 340] and not usable(void[1])
    assert pieces_of(parsed)[:4] == TWO_ROWS and rows_of(parsed) == [["Bottled Water", "2.50"], ["Total", "2.50"], ["Void"]]
    assert any("1 text pieces had no usable position" in note for note in parsed.notes)


def test_sc14_6_a_blank_piece_is_dropped_and_the_page_equals_the_two_row_page():
    assert main(reply("blank-piece")) == main(reply("two-rows"))
    assert PARSER(reply("blank-piece")) == PARSER(reply("two-rows"))


def test_sc14_6_cr_and_lf_in_a_text_read_as_spaces_and_the_result_is_stripped():
    assert pieces_of(main(reply("crlf"))) == [("Bottled  Water", [50, 100, 400, 130], False)]
    assert pieces_of(main("  Bottled\r\n" + "Water <|LOC_50|><|LOC_100|><|LOC_400|><|LOC_100|><|LOC_400|><|LOC_130|><|LOC_50|><|LOC_130|>"))[0][0] == "Bottled  Water"


def test_sc14_6_a_reply_whose_only_piece_is_blank_is_the_blank_failure():
    with pytest.raises(ValueError, match="blank"):
        main(reply("only-blank"))
    with pytest.raises(FormatError, match="blank"):
        PARSER(reply("only-blank"))


def test_sc14_7_the_same_reply_twice_gives_equal_pages_with_no_shared_state():
    for name in ("two-rows", "seven-tokens", "annotated", "markers"):
        first, second = main(reply(name)), main(reply(name))
        assert first == second and first is not second and first.spans is not second.spans and first.rows is not second.rows
        first.spans[0]["box"][0] = -1  # changing one result changes no other
        first.rows[0]["cells"].clear()
        assert main(reply(name)) == second
        assert PARSER(reply(name)) == PARSER(reply(name)) and PARSER(reply(name)).model_dump_json() == PARSER(reply(name)).model_dump_json()


@pytest.mark.parametrize("name", ["two-rows", "seven-tokens", "bad-tokens", "zero-area", "blank-piece", "crlf", "tilted", "annotated", "markers"])
def test_sc14_8_rescue_parses_exactly_as_main_and_has_no_table_issue(name):
    assert parse_reply("spotting", "rescue", reply(name)) == main(reply(name))
    assert PARSER(reply(name), attempt="rescue") == PARSER(reply(name))
    assert PARSER(reply(name), attempt="rescue").tables == [] and parse_reply("spotting", "rescue", reply(name)).table_issue is False


@pytest.mark.parametrize("name", ["two-rows", "seven-tokens", "bad-tokens", "zero-area", "blank-piece", "crlf", "tilted", "annotated", "markers"])
def test_sc14_9_there_are_no_tables_and_no_handwriting(name):
    parsed, page = main(reply(name)), PARSER(reply(name))
    assert parsed.tables == [] and page.tables == [] and parsed.table_issue is False
    assert all(handwritten is False for _, _, handwritten in pieces_of(parsed))
    assert all(cell["handwritten"] is False for row in parsed.rows for cell in row["cells"])


@pytest.mark.parametrize("name", ["blank", "no-loc", "begin-end", "only-blank"])
def test_sc14_10_an_error_never_quotes_the_reply(name):
    text = reply(name).replace("Bottled Water 2.50", f"{MARKER} {MARKER}") if name in ("no-loc", "begin-end") else reply(name)
    for attempt in ("main", "rescue"):
        with pytest.raises(ValueError) as raised:
            parse_reply("spotting", attempt, text)
        assert MARKER not in str(raised.value) + repr(raised.value) and "<|" not in str(raised.value).replace("<|LOC_n|>", "")
        with pytest.raises(FormatError) as formatted:
            PARSER(text, attempt=attempt)
        message = str(formatted.value) + repr(formatted.value)
        assert MARKER not in message and "Water" not in message and "<|LOC_BEGIN|>" not in message
        assert formatted.value.__cause__ is None and formatted.value.__suppress_context__


def test_sc14_the_three_failures_have_their_own_fixed_messages():
    """SC-13.1 – .3 at the parser: (a) blank, (b) text without a location token, (c) tokens but no text; the messages are fixed and differ."""
    with pytest.raises(FormatError, match="blank") as blank:
        PARSER(reply("blank"))
    with pytest.raises(FormatError) as dropped:
        PARSER(f"{MARKER} text with no token")
    with pytest.raises(FormatError, match="blank") as only:
        PARSER(reply("only-blank"))
    assert str(blank.value) == str(only.value) == f"{BLANK_RESPONSE} (spotting-parser)"
    assert str(dropped.value) == f"{SPOTTING_NO_LOCATION} (spotting-parser)" and "--special" in str(dropped.value)
    assert str(dropped.value) not in (str(blank.value), "The reply did not fit the format. (spotting-parser)")
    with pytest.raises(ValueError, match="blank"):
        main("  \r\n ")  # whitespace only, as the empty reply
    with pytest.raises(ValueError) as bare:
        main(reply("no-loc"))
    assert str(bare.value) == SPOTTING_NO_LOCATION


def test_sc14_no_other_reply_fails_to_parse():
    """SC-13.4: seven-tokens, bad-tokens and zero-area each parse to a page (the pieces are kept, unusable)."""
    for name in ("seven-tokens", "bad-tokens", "zero-area"):
        page = PARSER(reply(name), frame=ImageFrame.of((1000, 1000)))
        assert page.lines and page.eligibility in ("eligible", "untrusted_positions")


def test_sc14_11_the_json_shaped_replies_of_the_generic_parser_tests_raise_a_quoting_nothing_error():
    """SC-14.11: tests/test_shared_page.py iterates FORMAT_PARSERS; a JSON-shaped reply holds no location token, so spotting raises the fixed no-location error."""
    marker = "ZQX-RAW-ERR"
    replies = [json.dumps({"unexpected": marker}), '{"lines": [{"text": "' + marker, json.dumps({"lines": [{"text": marker, "indent": 1}], "extra": marker}),
               json.dumps({"full_text": [marker]}), json.dumps({"spans": [{"text_content": marker}], "extra": marker}), json.dumps([marker])]
    for text in replies:
        for attempt in ("main", "rescue"):
            with pytest.raises(FormatError) as raised:
                PARSER(text, attempt=attempt)
            assert "ZQX" not in str(raised.value) + repr(raised.value) and raised.value.__cause__ is None and raised.value.__suppress_context__
            assert str(raised.value) == f"{SPOTTING_NO_LOCATION} (spotting-parser)"


# --- SC-14.12: layouts and control markers ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["annotated", "markers"])
def test_sc14_12_the_annotated_form_and_the_marker_carrying_reply_give_the_two_row_page(name):
    expected, found = main(reply("two-rows")), main(reply(name))
    assert pieces_of(found) == pieces_of(expected) == TWO_ROWS
    assert (found.lines, found.rows, found.notes) == (expected.lines, expected.rows, expected.notes)
    assert found == expected and PARSER(reply(name)) == PARSER(reply("two-rows"))
    for text, _, _ in pieces_of(found):
        assert "<|" not in text and "|>" not in text and "</s>" not in text
    for row in found.rows:
        assert all("<|" not in cell["text"] and "</s>" not in cell["text"] for cell in row["cells"])


def test_sc14_12_nothing_between_one_pieces_last_token_and_the_next_text_gives_the_same_page():
    run_together = esf.spotting_answer(esf.TWO_ROWS, separator="")
    assert "\n" not in run_together and "|>Total<|" in run_together  # a piece's last token touches the next piece's text
    assert main(run_together) == main(reply("two-rows"))
    assert main(esf.spotting_answer(esf.TWO_ROWS, "annotated", separator="")) == main(reply("two-rows"))
    assert main(esf.spotting_answer(esf.TWO_ROWS, separator="\r\n")) == main(reply("two-rows"))


def test_sc14_12_a_reply_of_markers_alone_is_the_location_token_failure():
    """`begin-end` holds the text and `<|LOC_BEGIN|><|LOC_END|>`: they are markers, never location values (S-4)."""
    with pytest.raises(FormatError) as raised:
        PARSER(reply("begin-end"))
    assert str(raised.value) == f"{SPOTTING_NO_LOCATION} (spotting-parser)"
    for text in ("<|TEXT_START|>Bottled Water<|TEXT_END|>", "Total<|IMAGE_END|></s>", "</s>", "<|LOC_BEGIN|>x<|LOC_END|>"):
        with pytest.raises(ValueError, match="dropped the location tokens"):
            main(text)


def test_sc14_12_other_markers_and_a_trailing_end_of_text_are_dropped_wherever_they_sit():
    row = "<|LOC_10|><|LOC_20|><|LOC_90|><|LOC_20|><|LOC_90|><|LOC_40|><|LOC_10|><|LOC_40|>"
    for text in (f"<|BOS|>Milk{row}</s>", f"Milk{row}\n</s>", f"<|IMAGE_START|>Milk<|IMAGE_END|><|LOC_BEGIN|>{row}<|LOC_END|>"):
        assert pieces_of(main(text)) == [("Milk", [10, 20, 90, 40], False)]
    assert pieces_of(main(f"Milk</s>{row}"))[0][0] == "Milk</s>"  # only a trailing one is the end of the text


def test_sc14_12_a_reply_that_merely_holds_one_annotated_text_is_plain_and_loses_no_piece():
    """`markers` wraps its first text in TEXT_START/TEXT_END: pairing that one text with the first location block would lose the other three pieces."""
    assert len(main(reply("markers")).spans) == 4
    only_annotated = esf.spotting_answer(esf.TWO_ROWS[:1], "annotated")
    assert pieces_of(main(only_annotated)) == TWO_ROWS[:1]


def test_sc14_12_in_the_annotated_form_extra_texts_have_no_box_and_extra_blocks_are_dropped():
    box = "<|LOC_1|><|LOC_2|><|LOC_9|><|LOC_2|><|LOC_9|><|LOC_4|><|LOC_1|><|LOC_4|>"
    two_texts = f"<|TEXT_START|>A<|TEXT_END|><|TEXT_START|>B<|TEXT_END|><|LOC_BEGIN|>{box}<|LOC_END|>"
    assert pieces_of(main(two_texts)) == [("A", [1, 2, 9, 4], False), ("B", None, False)]
    two_blocks = f"<|TEXT_START|>A<|TEXT_END|><|LOC_BEGIN|>{box}<|LOC_END|><|LOC_BEGIN|>{box}<|LOC_END|>"
    assert pieces_of(main(two_blocks)) == [("A", [1, 2, 9, 4], False)]


# --- SC-15 (parser half): box geometry on the preview, within 1 px -------------------------------------------------------------------------------------------------

def drawn_receipt():
    """FX-RL: the synthetic grocery receipt of `receipt_layouts` (760×1158, under 1800 px on the long side) with its drawn boxes: [(text, [left, top, right, bottom])]."""
    receipt = receipt_layouts.make("grocery", "clean", 0)
    image, boxes = receipt_layouts.draw(receipt)
    cells = [(cell.text.strip(), box) for row, row_boxes in zip(receipt.rows, boxes) for cell, box in zip(row.cells, row_boxes) if cell.text.strip()]
    assert max(image.size) < 1800 and len(cells) > 10
    return image.size, cells


def answer_from(size, cells):
    """The reply a perfect model gives: each cell's four corners (TL, TR, BR, BL) as `round(px * 1000 / side)`."""
    width, height = size
    pieces = []
    for text, (left, top, right, bottom) in cells:
        corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
        pieces.append((text, [round(value * 1000 / side) for x, y in corners for value, side in ((x, width), (y, height))]))
    return esf.spotting_answer(pieces)


def sent_size(width, height):
    """The U-2 rule written out again, only to give the frame a sent size that differs from the preview's (the reader's own `spotting_size` is SL-03's)."""
    if width < 1500 and height < 1500:
        width, height = width * 2, height * 2
    new_h, new_w = round(height / 28) * 28, round(width / 28) * 28
    if new_h * new_w > 1_605_632:
        beta = (height * width / 1_605_632) ** 0.5
        new_h, new_w = int(height / beta / 28) * 28, int(width / beta / 28) * 28
    return new_w, new_h


def frame_for(preview, offset=(0, 0)):
    """The frame as capture builds it (plan P3): the sent image's size and the affine from it to the preview, `(Wp / Ws, 0, 0, Hp / Hs, ox, oy)`."""
    sent = sent_size(*preview)
    return ImageFrame(sent[0], sent[1], (preview[0] / sent[0], 0, 0, preview[1] / sent[1], offset[0], offset[1])), sent


def on_preview(piece, to_preview):
    a, b, c, d, e, f = to_preview
    left, top, right, bottom = piece.box
    return [a * left + c * top + e, b * left + d * top + f, a * right + c * bottom + e, b * right + d * bottom + f]


def direct(box, size, offset):
    """The box computed straight on the preview from the answered corners' enclosing box (0 - 1000), plus the offset (SC-15.2)."""
    return [box[0] / 1000 * size[0] + offset[0], box[1] / 1000 * size[1] + offset[1], box[2] / 1000 * size[0] + offset[0], box[3] / 1000 * size[1] + offset[1]]


def within(found, wanted, tolerance=1.0):
    return all(abs(a - b) <= tolerance for a, b in zip(found, wanted))


def test_sc15_parser_the_sent_size_differs_from_the_preview_size():
    sent = sent_size(760, 1158)
    assert sent != (760, 1158) and sent[0] * sent[1] <= 1_605_632 and sent_size(600, 1200) == (868, 1764) and sent_size(1600, 900) == (1596, 896)
    assert sent_size(4000, 3000) == (1456, 1092) and sent_size(1499, 1499) == (1260, 1260) and sent_size(1500, 1000) == (1512, 1008)


def test_sc15_parser_1_2_whole_image_pieces_lines_and_block_and_each_box_within_1_px_of_the_direct_box_and_the_drawn_box():
    preview, cells = drawn_receipt()
    frame, sent = frame_for(preview)
    text = answer_from(preview, cells)
    page = PARSER(text, frame=frame)
    assert page.eligibility == "eligible" and page.coordinate_system == "image_pixels" and tuple(page.to_preview) == frame.to_preview
    assert len(page.pieces) == len(cells) and page.layout_lines and page.blocks[0].kind == "text" and page.blocks[0].line_ids == [line.id for line in page.layout_lines]
    assert [piece.text for piece in page.pieces] == [text_ for text_, _ in cells]
    assert {id_ for line in page.layout_lines for id_ in line.piece_ids} == {piece.id for piece in page.pieces}  # every piece is on a line
    parsed = main(text)
    for piece, (_, drawn), answered in zip(page.pieces, cells, parsed.spans):
        assert piece.box[2] <= sent[0] + 1 and piece.box[3] <= sent[1] + 1  # the pieces are in pixels of the image sent
        found = on_preview(piece, page.to_preview)
        assert within(found, direct(answered["box"], preview, (0, 0)), 1e-6)  # SC-15.2, by construction
        assert within(found, drawn)  # SC-15.3 (and .5: the sent size is not the preview's)


def test_sc15_parser_4_a_region_carries_its_offset():
    preview, cells = drawn_receipt()
    frame, _ = frame_for(preview, (37, 412))
    text = answer_from(preview, cells)
    page = PARSER(text, frame=frame)
    for piece, (_, drawn), answered in zip(page.pieces, cells, main(text).spans):
        found = on_preview(piece, page.to_preview)
        assert within(found, direct(answered["box"], preview, (37, 412)), 1e-6)
        assert within(found, [drawn[0] + 37, drawn[1] + 412, drawn[2] + 37, drawn[3] + 412])


def test_sc15_parser_8_a_large_preview_is_held_to_the_direct_box_only():
    preview = (2250, 3000)
    frame, _ = frame_for(preview)
    text = esf.spotting_answer(esf.TWO_ROWS)
    page = PARSER(text, frame=frame)
    assert page.eligibility == "eligible" and len(page.pieces) == 4
    for piece, answered in zip(page.pieces, main(text).spans):
        assert within(on_preview(piece, page.to_preview), direct(answered["box"], preview, (0, 0)), 1e-6)  # no drawn-box check at 3000 px (G-5)


def test_sc15_parser_6_no_frame_or_no_usable_box_is_no_positions():
    assert PARSER(reply("two-rows")).eligibility == "no_positions"
    frame, _ = frame_for((760, 1158))
    unusable = esf.spotting_answer([("One", [1, 2, 3, 4, 5, 6, 7]), ("Two", [1, 2, 3]), ("Three", [10, 10, 10, 10, 10, 20, 10, 20])])
    page = PARSER(unusable, frame=frame)
    assert page.eligibility == "no_positions" and not page.pieces and [line.text for line in page.lines] == ["One", "Two", "Three"]
    assert PARSER(reply("two-rows"), frame=frame).eligibility == "eligible"


def test_sc15_parser_7_most_boxes_unusable_is_untrusted_positions_and_a_few_is_eligible_with_the_note_as_spans():
    frame, _ = frame_for((760, 1158))
    good = esf.TWO_ROWS[0]
    mostly = esf.spotting_answer([good, ("Bad", [1, 2, 3]), ("Worse", [1, 2, 3, 4]), ("Worst", [1, 2])])
    page = PARSER(mostly, frame=frame)
    assert page.eligibility == "untrusted_positions" and page.position_review == "other" and len(page.pieces) == 1
    assert NO_POSITION in main(mostly).notes
    spans = FORMAT_PARSERS["spans"](json.dumps(spans_answer([("Good", [10, 10, 100, 30]), ("Bad", None), ("Worse", None), ("Worst", None)])), frame=ImageFrame.of((760, 1158)))
    assert spans.eligibility == page.eligibility  # the same as spans does
    few = PARSER(reply("seven-tokens"), frame=frame)
    assert few.eligibility == "eligible" and len(few.pieces) == 4 and any("no usable position" in note for note in main(reply("seven-tokens")).notes)


def test_sc15_parser_a_spotting_page_without_a_frame_unit_leaves_spans_pages_byte_identical():
    """`positions` gains one keyword; a spans page (unit 1.0) is what it was."""
    text = json.dumps(spans_answer([("Coffee", [40, 100, 140, 128]), ("3.50", [600, 100, 700, 128])]))
    page = FORMAT_PARSERS["spans"](text, frame=ImageFrame.of((800, 600), 90, 0.5))
    assert [piece.box for piece in page.pieces] == [(40.0, 100.0, 140.0, 128.0), (600.0, 100.0, 700.0, 128.0)] and page.text_size == 28.0
