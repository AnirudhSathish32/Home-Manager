"""The `spotting` reading format of specs/eval-model-servers (SC-12 – SC-18). Today this file holds SL-02: the parser (SC-14, SC-13.4) and its box geometry (SC-15, parser half),
and SL-03: the reader (SC-12, SC-13) and the constants of SC-21.5 and .7.

The replies are the FX-SPOT files of tests/eval_model_servers_data/spotting/, read as bytes (they hold CR, LF and `<|...|>` control markers that must reach the parser untouched).
Nothing here starts a server or reads any document outside the repository: the receipts are the synthetic layouts of `evals/receipt_layouts`.
"""

import base64
import hashlib
import io
import json
from pathlib import Path
import re
import struct

from PIL import Image
import pytest

from evals import receipt_layouts
from home_manager.documents.format_parsers import (BLANK_RESPONSE, FORMAT_PARSERS, SPOTTING_NO_LOCATION, FormatError, ImageFrame, parse_reply)
from home_manager.documents.vision_layout import NO_POSITION, usable
from home_manager.documents.receipt_schema import ReceiptResult
from home_manager.models.model_client import recording
from home_manager.models.vision import (DEFAULT_FORMAT, FORMAT_READERS, READING_FORMATS, VISION_VERSION, VisionConfig, active_format, reading_format, spotting_sent_size,
                                        transcribe, transcribe_preview)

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
    assert READING_FORMATS["spotting"] == "receipt-vision-spotting-1"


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


@pytest.mark.parametrize("digits", [5, 5000])
def test_sl12_r4_an_oversized_numeric_location_token_is_an_unusable_piece_not_a_parse_error(digits):
    """Code review round 1, R-4 (FR-12, FR-13): `int` of a 5,000-digit token raised ValueError past Python's digit limit and aborted the whole reply."""
    huge = "7" * digits
    tokens = "".join(f"<|LOC_{value}|>" for value in (huge, 0, 10, 0, 10, 10, 0, 10))
    parsed = main(f"Over{tokens}Bottled Water" + "".join(f"<|LOC_{value}|>" for value in (0, 0, 10, 0, 10, 10, 0, 10)))
    assert [(text, box) for text, box, _ in pieces_of(parsed)] == [("Over", None), ("Bottled Water", [0, 0, 10, 10])]
    assert any("1 text pieces had no usable position" in note for note in parsed.notes)


def test_sl12_r4_leading_zeros_still_read_as_the_number_whatever_their_count():
    tokens = "".join(f"<|LOC_{value}|>" for value in ("0" * 5000 + "10", "000", "20", "0010", "0020", "0020", "000010", "0020"))
    assert [(text, box) for text, box, _ in pieces_of(main(f"Padded{tokens}"))] == [("Padded", [10, 0, 20, 20])]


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


def frame_for(preview, offset=(0, 0)):
    """The frame as capture builds it (plan P3): the sent image's size and the affine from it to the preview, `(Wp / Ws, 0, 0, Hp / Hs, ox, oy)`."""
    sent = spotting_sent_size(*preview)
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
    sent = spotting_sent_size(760, 1158)
    assert sent != (760, 1158) and sent[0] * sent[1] <= 1_605_632 and spotting_sent_size(600, 1200) == (868, 1764) and spotting_sent_size(1600, 900) == (1596, 896)
    assert spotting_sent_size(4000, 3000) == (1456, 1092) and spotting_sent_size(1499, 1499) == (1260, 1260) and spotting_sent_size(1500, 1000) == (1512, 1008)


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


# --- SC-12, SC-13: the reader ---------------------------------------------------------------------------------------------------------------------------------------
# A synthetic loopback double (conftest `local_model`) answers with the raw FX-SPOT text; nothing here reads a document outside the repository.

# The plan's U-2 table, as literals (S-2): never computed here with `spotting_size`. width×height of the input -> the PNG sent.
SENT_SIZES = {(600, 1200): (868, 1764), (1600, 900): (1596, 896), (4000, 3000): (1456, 1092), (1499, 1499): (1260, 1260), (1500, 1000): (1512, 1008),
              (1499, 1500): (1260, 1260)}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
REQUEST_KEYS = {"model", "messages", "max_tokens", "stream", "stream_options", "temperature"}
EMPTY_REPLY = "The model's final response was empty"


@pytest.fixture(scope="module")
def fx_img(tmp_path_factory):
    """FX-IMG: the six synthetic PNGs of the table, by size."""
    return esf.make_images(tmp_path_factory.mktemp("fx-img"))


def prepare(folder, source):
    """A prepared folder for `transcribe_preview`: `preview.png` (the source's bytes) and a `prepared.json` of no regions, no lines."""
    folder.mkdir()
    (folder / "preview.png").write_bytes(Path(source).read_bytes())
    width, height = Image.open(source).size
    prepared = ReceiptResult(input_hash="0" * 64, image_format="PNG", original_width=width, original_height=height, width=width, height=height, engine={}, model_hashes={},
                             blocks=[], lines=[], ocr_text="", extracted_text="", codes=[], issues=[])
    (folder / "prepared.json").write_text(prepared.model_dump_json(), encoding="utf-8")
    return folder


def folder_state(folder):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(folder.iterdir())}


def sent_png(request):
    """(PNG bytes, (width, height) from its header) of the one image a spotting request carries."""
    [part] = [part for part in request["messages"][0]["content"] if part["type"] == "image_url"]
    url = part["image_url"]["url"]
    assert url.startswith("data:image/png;base64,")
    png = base64.b64decode(url[len("data:image/png;base64,"):], validate=True)
    assert png[:8] == PNG_SIGNATURE and png[12:16] == b"IHDR"
    return png, struct.unpack(">II", png[16:24])


def read_spotting(local_model, folder, raw=None):
    """One `transcribe_preview` of `folder` under the spotting format against the double, which answers `raw` (default: the two-row reply)."""
    local_model["raw_outputs"] = [reply("two-rows") if raw is None else raw] * 4
    local_model["requests"].clear()
    with reading_format("spotting"):
        transcribe_preview(folder, local_model["config"])
    return json.loads((folder / "result.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("size", list(SENT_SIZES))
def test_sc12_1_2_3_the_request_is_one_user_message_with_the_image_then_spotting_and_the_png_is_the_u2_size_and_the_preview_is_untouched(size, fx_img, tmp_path, local_model):
    folder = prepare(tmp_path / "prepared", fx_img[size])
    before = folder_state(folder)
    result = read_spotting(local_model, folder)
    [request] = local_model["requests"]
    assert set(request) == REQUEST_KEYS and request["max_tokens"] == 8192 and "response_format" not in request and "chat_template_kwargs" not in request
    [message] = request["messages"]  # No system message.
    assert message["role"] == "user" and [part["type"] for part in message["content"]] == ["image_url", "text"]  # The image first (plan P1).
    image_part, text_part = message["content"]
    assert set(image_part) == {"type", "image_url"} and set(image_part["image_url"]) == {"url"}  # The part shape `spans` sends.
    assert text_part == {"type": "text", "text": "Spotting:"}
    png, found = sent_png(request)
    assert found == SENT_SIZES[size] and Image.open(io.BytesIO(png)).size == found  # Read from the sent PNG's header, then by decoding it.
    assert found[0] * found[1] <= 2048 * 28 * 28 == 1_605_632
    assert folder_state(folder) == {**before, "result.json": folder_state(folder)["result.json"]} and "preview.png" in before  # SC-12.3: only result.json is new.
    assert result["engine"]["prompt_version"] == "receipt-vision-spotting-1" and result["parser_version"] == VISION_VERSION
    assert [line["text"] for line in result["lines"]] == ["Bottled Water 2.50", "Total 2.50"]


def test_sc12_2_the_table_is_literal_and_doubling_is_shown_by_600_by_1200():
    assert list(SENT_SIZES.items()) == [((600, 1200), (868, 1764)), ((1600, 900), (1596, 896)), ((4000, 3000), (1456, 1092)), ((1499, 1499), (1260, 1260)),
                                        ((1500, 1000), (1512, 1008)), ((1499, 1500), (1260, 1260))]
    assert SENT_SIZES[(600, 1200)] != (588, 1204)  # Undoubled, 600×1200 would be 588×1204.
    assert all(width % 28 == 0 and height % 28 == 0 for width, height in SENT_SIZES.values())


def test_sc12_6_transcribe_of_a_file_sends_the_same_shape_resize_and_png(fx_img, local_model):
    local_model["raw_outputs"] = [reply("two-rows")]
    with reading_format("spotting"):
        reading = transcribe(local_model["config"], fx_img[(600, 1200)])
    [request] = local_model["requests"]
    assert set(request) == REQUEST_KEYS and [part["type"] for part in request["messages"][0]["content"]] == ["image_url", "text"]
    assert sent_png(request)[1] == (868, 1764) and request["messages"][0]["content"][1]["text"] == "Spotting:" and len(request["messages"]) == 1
    assert reading.format == "spotting" and [text for text, _ in reading.lines] == ["Bottled Water 2.50", "Total 2.50"]


def test_sc12_the_sent_png_is_what_the_u2_steps_make(fx_img):
    """The bytes are Pillow's default PNG of the LANCZOS-doubled, RGB, BICUBIC-resized image (plan P1)."""
    from home_manager.models.vision import spotting_png
    source = fx_img[(600, 1200)].read_bytes()
    png, size = spotting_png(source)
    expected = Image.open(io.BytesIO(source)).resize((1200, 2400), Image.Resampling.LANCZOS).convert("RGB").resize((868, 1764), Image.Resampling.BICUBIC)
    assert size == (868, 1764) and Image.open(io.BytesIO(png)).tobytes() == expected.tobytes()
    assert spotting_png(source) == (png, size)  # Deterministic.
    with pytest.raises(ValueError, match="too narrow or too wide") as wide:
        buffer = io.BytesIO()
        Image.new("RGB", (2100, 10), "white").save(buffer, format="PNG")
        spotting_png(buffer.getvalue())
    assert "2100" not in str(wide.value)


def test_sc12_4_a_reply_cut_off_by_the_length_is_asked_once_more_with_the_larger_budget_and_a_second_cut_is_truncated(fx_img, tmp_path, local_model):
    from evals.graders import failure_kind
    folder = prepare(tmp_path / "prepared", fx_img[(600, 1200)])
    local_model["finish_reasons"] = ["length", "stop"]
    local_model["raw_outputs"] = ["Bottled", reply("two-rows")]
    with reading_format("spotting"):
        transcribe_preview(folder, local_model["config"])
    first, second = local_model["requests"]
    assert first["max_tokens"] == 8192 and second["max_tokens"] == 16384 and {**second, "max_tokens": 8192} == first
    local_model["requests"].clear()
    local_model["finish_reasons"] = ["length", "length"]
    local_model["raw_outputs"] = ["Bottled", "Bottled"]
    attempts = []
    with recording(attempts.append), reading_format("spotting"), pytest.raises(ValueError) as cut:
        transcribe_preview(folder, local_model["config"])
    assert len(local_model["requests"]) == 2 and "Bottled" not in str(cut.value) and failure_kind(str(cut.value), attempts) == "truncated"


@pytest.mark.parametrize("name", ["no-loc", "only-blank", "begin-end"])
def test_sc12_5_a_reply_that_fails_to_parse_gets_no_second_request_with_another_prompt_or_schema(name, fx_img, tmp_path, local_model):
    folder = prepare(tmp_path / "prepared", fx_img[(600, 1200)])
    local_model["raw_outputs"] = [reply(name)] * 3
    with reading_format("spotting"), pytest.raises(ValueError):
        transcribe_preview(folder, local_model["config"])
    assert len(local_model["requests"]) == 1 and "response_format" not in local_model["requests"][0]  # C-ORDER: one chat, no rescue (OD-3, SC-13.6).


# --- SC-13: the ways a reply fails ------------------------------------------------------------------------------------------------------------------------------------

def failed_with(local_model, folder, raw):
    local_model["raw_outputs"] = [raw] * 4
    local_model["requests"].clear()
    with reading_format("spotting"), pytest.raises(ValueError) as caught:
        transcribe_preview(folder, local_model["config"])
    return caught.value


def test_sc13_2_text_without_a_location_token_fails_with_the_fixed_message_that_names_the_dropped_tokens(fx_img, tmp_path, local_model):
    folder = prepare(tmp_path / "prepared", fx_img[(600, 1200)])
    text = reply("no-loc").replace("Bottled Water 2.50", f"{MARKER} Bottled Water 2.50")
    error = failed_with(local_model, folder, text)
    assert str(error) == SPOTTING_NO_LOCATION != BLANK_RESPONSE and str(error) != "The reply did not fit the format."
    assert "dropped the location tokens" in str(error) and "--special" in str(error)
    assert MARKER not in str(error) + repr(error) and "Water" not in str(error) + repr(error)  # SC-13.5
    assert len(local_model["requests"]) == 1  # SC-13.6


def test_sc13_3_tokens_but_no_text_is_the_blank_response_and_quotes_nothing(fx_img, tmp_path, local_model):
    folder = prepare(tmp_path / "prepared", fx_img[(600, 1200)])
    error = failed_with(local_model, folder, reply("only-blank"))
    assert str(error) == BLANK_RESPONSE == "Model response was blank." and "LOC" not in str(error) + repr(error)
    assert len(local_model["requests"]) == 1


def test_sc13_1_a_blank_or_whitespace_reply_is_blank_to_the_parser_and_empty_to_the_server_layer(fx_img, tmp_path, local_model):
    """SC-13.1 (E1, contract round 5): a stream that is empty after `strip()` never reaches a parser, in any format. The stream reader (`model_stream.py:86-87`) raises
    EmptyCompletion, and the app's one larger retry (`model_client.py:281-287`) asks again and then says the final response was empty. The parser alone still answers
    BLANK_RESPONSE for the same strings (asserted here and in test_sc14_the_three_failures...). This test pins what the code does."""
    folder = prepare(tmp_path / "prepared", fx_img[(600, 1200)])
    for blank in ("", "  \r\n "):
        with pytest.raises(ValueError) as parsed:
            main(blank)
        assert str(parsed.value) == BLANK_RESPONSE
        error = failed_with(local_model, folder, blank)
        assert str(error).startswith(EMPTY_REPLY) and len(local_model["requests"]) == 2 and "<|" not in str(error)
        assert [request["max_tokens"] for request in local_model["requests"]] == [8192, 16384]  # The app's one larger retry, and nothing else: no rescue.


def test_sc13_4_a_reply_with_bad_token_groups_still_parses_to_a_page(fx_img, tmp_path, local_model):
    folder = prepare(tmp_path / "prepared", fx_img[(600, 1200)])
    for name in ("bad-tokens", "seven-tokens", "zero-area"):
        result = read_spotting(local_model, folder, reply(name))
        assert result["lines"] and any(issue["code"] == "vision_positions_unusable" for issue in result["issues"])


def test_sc13_8_9_blank_and_only_blank_are_classified_as_a_blank_v7_lines_reply_is_today_and_the_failure_kinds_are_unchanged():
    from evals.graders import FAILURE_KINDS, failure_kind
    ch6 = json.loads((Path(__file__).parent / "eval_model_servers_data" / "ch" / "ch6.json").read_text(encoding="utf-8"))
    ch7 = json.loads((Path(__file__).parent / "eval_model_servers_data" / "ch" / "ch7.json").read_text(encoding="utf-8"))
    assert list(FAILURE_KINDS) == ch6["FAILURE_KINDS"]  # SC-13.9
    assert failure_kind(SPOTTING_NO_LOCATION) == "parse_fail" and failure_kind(f"Reading failed: {SPOTTING_NO_LOCATION}") == "parse_fail"  # SC-13.7
    assert failure_kind(BLANK_RESPONSE) == ch7["documents"]["failure"] == ch7["tasks"]["failure"] == "other"  # SC-13.8: only-blank, as a blank v7-lines reply.


def spotting_config(local_model, reading="spotting"):
    return {"base_url": local_model["config"].base_url, "timeout_seconds": 60, "sampling": {},
            "candidates": [{"name": "synthetic", "vision": "synthetic-vision", "reasoning": "synthetic-reasoning", "reading_format": reading}]}


@pytest.fixture(scope="module")
def two_photos(tmp_path_factory):
    """FX-SUB: the two photo receipts of FX-SYN (c1, c2), as a marked corpus of two cases."""
    root = tmp_path_factory.mktemp("fx-syn")
    synthetic = esf.make_synthetic(root / "synthetic")
    return esf.make_sub(synthetic.root, root / "sub")


@pytest.mark.parametrize("raw, status, failure, counted", [(reply("no-loc"), "read_failed", "parse_fail", "parse_fail"), (reply("only-blank"), "read_failed", "other", "other"),
                                                           (reply("blank"), "read_failed", "truncated", "truncated")])
def test_sc13_7_8_a_documents_run_counts_the_failure_of_each_reply(raw, status, failure, counted, two_photos, tmp_path, local_model):
    from evals.run import run
    local_model["raw_outputs"] = [raw] * 20
    folder = run(two_photos, spotting_config(local_model), network_guard=False, echo=lambda _: None, vision_only=True)
    lines = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2 and {line["status"] for line in lines} == {status}
    assert {line["details"]["failure"] for line in lines} == {failure} and {line["reading_format"] for line in lines} == {"spotting"}
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    [candidate] = summary["candidates"].values()
    assert candidate["failures"][counted] == 2 and sum(candidate["failures"].values()) == 2
    assert not any(key in json.dumps(summary) for key in ("Bottled", "location tokens"))


# `blank` ends as "truncated" (SC-13.8, E1), not as CH-7's "other": see test_sc13_1 (the empty stream is the app's EmptyCompletion path, which `failure_kind` reads as a spent budget
# after the larger retry). CH-7's own blank reply is a parsed one (`vision_answer("   ")`), the counterpart of `only-blank`.
@pytest.mark.parametrize("raw, failure", [(reply("no-loc"), "parse_fail"), (reply("only-blank"), "other"), (reply("blank"), "truncated")])
def test_sc13_7_8_a_task_run_names_the_failure_of_the_transcription_line(raw, failure, tmp_path, local_model):
    from evals.tasks.runner import run_tasks
    local_model["raw_outputs"] = [raw] * 20
    folder = run_tasks(spotting_config(local_model), ["transcription"], out=tmp_path, network_guard=False, echo=lambda _: None, case_limit=1)
    [line] = [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert line["status"] == "failed" and line["failure"] == failure and line["reading_format"] == "spotting"


# --- SC-21.5, SC-21.7: what the reader leaves alone -------------------------------------------------------------------------------------------------------------------------

def test_sc21_5_the_ch6_constants_are_unchanged_and_spotting_has_its_own_entries():
    from home_manager.documents.format_parsers import FORMAT_PARSERS as parsers
    from home_manager.models.model_client import DEFAULT_TEMPERATURE, VOLATILE_METADATA
    ch6 = json.loads((Path(__file__).parent / "eval_model_servers_data" / "ch" / "ch6.json").read_text(encoding="utf-8"))
    assert READING_FORMATS["v7-lines"] == ch6["READING_FORMATS_v7_lines"] and parsers["v7-lines"].VERSION == ch6["FORMAT_PARSERS_v7_lines_VERSION"]
    assert VISION_VERSION == ch6["VISION_VERSION"] and DEFAULT_FORMAT == ch6["DEFAULT_FORMAT"] == "v7-lines" and DEFAULT_TEMPERATURE == ch6["DEFAULT_TEMPERATURE"]
    assert sorted(VOLATILE_METADATA) == ch6["VOLATILE_METADATA"]
    assert READING_FORMATS["spotting"] == "receipt-vision-spotting-1" and FORMAT_READERS["spotting"].__name__ == "_transcribe_spotting"


def test_sc21_7_the_app_never_selects_spotting_and_its_reading_still_parses_with_v7_lines_only():
    assert active_format() == DEFAULT_FORMAT == "v7-lines"
    src = Path(__file__).parent.parent / "src" / "home_manager"
    offenders = [str(path.relative_to(src)) for path in [*(src / "app").rglob("*"), src / "documents" / "reading_stages.py"]
                 if path.is_file() and path.suffix in (".py", ".js", ".html", ".css") and re.search(r"spotting", path.read_text(encoding="utf-8"), re.IGNORECASE)]
    assert offenders == []
    stages = (src / "documents" / "reading_stages.py").read_text(encoding="utf-8")
    assert re.findall(r"FORMAT_PARSERS\[[^\]]*\]", stages) == ['FORMAT_PARSERS["v7-lines"]']
