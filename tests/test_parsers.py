from pathlib import Path

import pytest

from filmforce.tools.script_parsers import parse_fdx, parse_script

SAMPLE_FDX = """<?xml version="1.0" encoding="UTF-8"?>
<FinalDraft DocumentType="Script" Template="No" Version="4">
  <TitlePage>
    <Content>
      <Paragraph><Text>NIGHT TRAIN</Text></Paragraph>
      <Paragraph><Text>Written by</Text></Paragraph>
      <Paragraph><Text>Alex Rivera</Text></Paragraph>
    </Content>
  </TitlePage>
  <Content>
    <Paragraph Type="Scene Heading"><Text>EXT. PLATFORM FOUR - NIGHT</Text></Paragraph>
    <Paragraph Type="Action"><Text>Heavy rain hammers the steel canopy.</Text></Paragraph>
    <Paragraph Type="Character"><Text>SAM (V.O.)</Text></Paragraph>
    <Paragraph Type="Dialogue"><Text>We are running out of time.</Text></Paragraph>
    <Paragraph Type="Scene Heading"><Text>INT. TRAIN CAR - DAWN</Text></Paragraph>
    <Paragraph Type="Action"><Text>Empty seats glow gold.</Text></Paragraph>
  </Content>
</FinalDraft>
"""


def test_parse_fdx_extracts_title_scenes_and_cast():
    doc = parse_fdx(SAMPLE_FDX)
    assert doc.title == "NIGHT TRAIN"
    assert doc.author == "Alex Rivera"
    assert len(doc.scenes) == 2
    assert doc.scenes[0].int_ext == "EXT"
    assert doc.scenes[0].location == "Platform Four"
    assert doc.scenes[0].time_of_day == "NIGHT"
    assert doc.scenes[0].characters == ["SAM"]
    assert doc.scenes[0].dialogue_lines == 1
    assert doc.scenes[1].time_of_day == "DAWN"


def test_parse_fdx_rejects_doctype_entity():
    unsafe = '<!DOCTYPE foo [<!ENTITY xxe "boom">]><FinalDraft><Content/></FinalDraft>'
    with pytest.raises(ValueError, match="DOCTYPE/ENTITY"):
        parse_fdx(unsafe)


def test_parse_script_dispatches_fountain_and_fdx(tmp_path: Path):
    fountain_file = tmp_path / "mini.fountain"
    fountain_file.write_text("Title: MINI\n\nINT. ROOM - DAY\n\nQuiet.\n", encoding="utf-8")
    doc_f = parse_script(fountain_file)
    assert doc_f.title == "MINI" and len(doc_f.scenes) == 1

    fdx_file = tmp_path / "mini.fdx"
    fdx_file.write_text(SAMPLE_FDX, encoding="utf-8")
    doc_x = parse_script(fdx_file)
    assert doc_x.title == "NIGHT TRAIN" and len(doc_x.scenes) == 2


def test_parse_script_rejects_unknown_extension(tmp_path: Path):
    bad = tmp_path / "notes.docx"
    bad.write_text("hi", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported script format"):
        parse_script(bad)
