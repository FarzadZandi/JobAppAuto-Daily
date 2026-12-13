"""Text widths in Calibri, for the line layout of the CV (Setup for anyone, HQ review 2026-12-11).

A station line holds the station on the left and its dates at the right margin. A station too long to share its first
line with its dates wraps on the left: the CV renderer breaks it where that line ends, so the dates stay on the first
line (``cvbuild.station_line``). The advance widths are those of Carlito (SIL Open Font License 1.1), which has the same
widths as Calibri, so Word with Calibri and LibreOffice with Carlito lay a line out alike. Units: 1/2048 em, without
kerning (kerning only narrows a line, so a sum of advances never says a line fits when it does not). A character that
is not in the table counts as the widest one. No font file and no glyph is part of the package.
"""
from __future__ import annotations

CM_PER_PT = 2.54 / 72
UNITS_PER_EM = 2048
LINE_HEIGHT_EM = 2500 / 2048   # Calibri's single line spacing (ascender, descender and line gap)

_CHARS = ' !"#$%&\'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖØÙÚÛÜÝÞßàáâãäåæçèéêëìíîïðñòóôõöøùúûüýþÿ\xa0–—‘’‚“”„•…€§°²³µ«»ŁłŚśŹźŻżĆćŃńĄąĘęŠšŽžČčŘřĚěŮůĞğİıŞşŐőŰűŒœ'
_REGULAR = (
    463, 667, 821, 1020, 1038, 1464, 1397, 452, 621, 621, 1020, 1020, 511, 627, 517, 791, 1038, 1038, 1038, 1038,
    1038, 1038, 1038, 1038, 1038, 1038, 548, 548, 1020, 1020, 1020, 949, 1831, 1185, 1114, 1092, 1260, 1000, 941,
    1292, 1276, 516, 653, 1064, 861, 1751, 1322, 1356, 1058, 1378, 1112, 941, 998, 1314, 1162, 1822, 1063, 998, 959,
    628, 791, 628, 1020, 1020, 596, 981, 1076, 866, 1076, 1019, 625, 964, 1076, 470, 490, 931, 470, 1636, 1076,
    1080, 1076, 1076, 714, 801, 686, 1076, 925, 1464, 887, 927, 809, 644, 943, 644, 1020, 1185, 1185, 1185, 1185,
    1185, 1185, 1563, 1092, 1000, 1000, 1000, 1000, 516, 516, 516, 516, 1279, 1322, 1356, 1356, 1356, 1356, 1356,
    1359, 1314, 1314, 1314, 1314, 998, 1058, 1080, 981, 981, 981, 981, 981, 981, 1583, 866, 1019, 1019, 1019, 1019,
    470, 470, 470, 470, 1076, 1076, 1080, 1080, 1080, 1080, 1080, 1084, 1076, 1076, 1076, 1076, 927, 1076, 927, 463,
    1020, 1854, 511, 511, 511, 857, 857, 857, 1020, 1414, 1038, 1020, 694, 688, 685, 1126, 1049, 1049, 880, 507,
    941, 801, 959, 809, 959, 809, 1092, 866, 1322, 1076, 1185, 981, 1000, 1019, 941, 801, 959, 809, 1092, 866, 1112,
    714, 1000, 1019, 1314, 1076, 1292, 964, 516, 470, 941, 801, 1356, 1080, 1314, 1076, 1775, 1740,
)
_BOLD = (
    463, 667, 898, 1020, 1038, 1493, 1443, 478, 638, 638, 1020, 1020, 528, 627, 547, 880, 1038, 1038, 1038, 1038,
    1038, 1038, 1038, 1038, 1038, 1038, 565, 565, 1020, 1020, 1020, 949, 1840, 1241, 1148, 1084, 1291, 999, 940,
    1305, 1292, 546, 678, 1120, 866, 1790, 1349, 1385, 1090, 1405, 1153, 968, 1014, 1337, 1211, 1856, 1128, 1064,
    979, 665, 880, 665, 1020, 1020, 615, 1011, 1099, 857, 1099, 1031, 648, 971, 1099, 503, 523, 983, 503, 1666,
    1099, 1101, 1099, 1099, 728, 817, 710, 1099, 969, 1526, 941, 970, 814, 704, 973, 704, 1020, 1241, 1241, 1241,
    1241, 1241, 1241, 1588, 1084, 999, 999, 999, 999, 546, 546, 546, 546, 1309, 1349, 1385, 1385, 1385, 1385, 1385,
    1394, 1337, 1337, 1337, 1337, 1064, 1090, 1136, 1011, 1011, 1011, 1011, 1011, 1011, 1587, 857, 1031, 1031, 1031,
    1031, 503, 503, 503, 503, 1099, 1099, 1101, 1101, 1101, 1101, 1101, 1114, 1099, 1099, 1099, 1099, 970, 1099,
    970, 463, 1020, 1854, 528, 528, 528, 891, 891, 891, 1020, 1457, 1038, 1020, 701, 692, 688, 1154, 1103, 1103,
    886, 540, 968, 817, 979, 814, 979, 814, 1084, 857, 1349, 1099, 1241, 1011, 999, 1031, 968, 817, 979, 814, 1084,
    857, 1153, 728, 999, 1031, 1337, 1099, 1305, 971, 546, 503, 968, 817, 1385, 1101, 1337, 1099, 1790, 1726,
)
REGULAR = dict(zip(_CHARS, _REGULAR))
BOLD = dict(zip(_CHARS, _BOLD))
WIDEST = max(_REGULAR + _BOLD)


def width_cm(text: str, size_pt: float, *, bold: bool = False) -> float:
    """The width of ``text`` in Calibri at ``size_pt``, in cm (never less than Word or LibreOffice draw it)."""
    table = BOLD if bold else REGULAR
    return sum(table.get(char, WIDEST) for char in text) / UNITS_PER_EM * size_pt * CM_PER_PT


def line_height_cm(size_pt: float) -> float:
    """The height of one line of Calibri at ``size_pt`` with single line spacing, in cm."""
    return LINE_HEIGHT_EM * size_pt * CM_PER_PT
