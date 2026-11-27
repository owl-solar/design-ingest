"""Value search on invented documents with known answers.

The documents and the rules have the same author: these tests show that the code works as
meant, not how well it does on real documents.
"""
from types import SimpleNamespace

import pytest

from design_ingest import find_values, load_rules
from design_ingest.values import label_value_rows, page_hits, search_pages

CATALOGUE = load_rules()

DATASHEET_A = """Invented battery container A
Energy capacity: 5.0 MWh (BOL, DC), 4.6 MWh (EOL, DC)
Round-trip efficiency: 88.5 % at DC
Maximum DC voltage 1 500 V
Nominal AC voltage: 690 V
Auxiliary supply voltage: 0.4 kV
Auxiliary power consumption (kW) 25
Cooling system: liquid-cooled
Ingress protection: IP55
\f
Mechanical data
Dimensions (L x W x H): 6058 x 2438 x 2896 mm
Shipping weight: 36 000 kg
Minimum clearance: 150 mm
Operating temperature: -30 °C to +50 °C
Noise level: 75 dBA at 1 m
Altitude: up to 2000 m
Communication protocols: Modbus TCP, CAN
Communication links: optical fibre
Communication ports: RS485, Ethernet
External 24 V DC supply is not required
"""

DATASHEET_B = """Invented inverter and transformer B
PCS rated power: 4400 kVA at 40 °C
MV transformer rating: 5 MVA
Seismic rating: IEEE 693 moderate
Auxiliary power demand:
1,500 kW
The unit can be delivered in 20 weeks.
Weight of the control cabinet: 40 kg
"""

RFP = """Invented request for proposal
The active power at POI shall be 100 MW.
Energy capacity at POI: 400 MWh at BOL
POI voltage: 110 kV
Grid frequency: 50 Hz
A 4-hour discharge duration is required.
Short-circuit current: 31.5 kA
Delivery terms: DAP site
"""

# (parameter, written value, unit, condition, page)
EXPECTED = {
    "a.txt": {
        ("container_energy_capacity", "5.0", "MWh", "stage=BOL;point=DC", 1),
        ("container_energy_capacity", "4.6", "MWh", "stage=EOL;point=DC", 1),
        ("round_trip_efficiency", "88.5", "%", "point=DC", 1),
        ("container_dc_voltage_max", "1 500", "V", "", 1),
        ("container_ac_voltage", "690", "V", "", 1),
        ("aux_supply_voltage", "0.4", "kV", "", 1),
        ("aux_power_demand", "25", "kW", "", 1),
        ("cooling_type", "liquid", None, "", 1),
        ("ingress_protection", "IP55", None, "", 1),
        ("container_length", "6058", "mm", "", 2),
        ("container_width", "2438", "mm", "", 2),
        ("container_height", "2896", "mm", "", 2),
        ("container_weight", "36 000", "kg", "", 2),
        ("container_clearance_min", "150", "mm", "", 2),
        ("ambient_temp_min", "-30", "degC", "", 2),
        ("ambient_temp_max", "+50", "degC", "", 2),
        ("noise_level", "75", "dBA", "", 2),
        ("site_altitude", "2000", "m", "", 2),
        ("comm_protocol", "Modbus TCP, CAN", None, "", 2),
        ("comm_media", "optical fibre", None, "", 2),
        ("comm_interface", "RS485, Ethernet", None, "", 2),
        ("external_24v_dc_input", "no", None, "", 2),
    },
    "b.txt": {
        ("pcs_rated_power", "4400", "kVA", "temp_c=40", 1),
        ("mv_transformer_rating", "5", "MVA", "", 1),
        ("seismic_rating", "IEEE 693 moderate", None, "", 1),
        ("aux_power_demand", "1,500", "kW", "", 1),
    },
    "rfp.txt": {
        ("poi_active_power", "100", "MW", "", 1),
        ("poi_energy_capacity", "400", "MWh", "stage=BOL", 1),
        ("poi_voltage", "110", "kV", "", 1),
        ("grid_frequency", "50", None, "", 1),
        ("discharge_duration", "4", "h", "", 1),
        ("short_circuit_current_poi", "31.5", "kA", "", 1),
        ("delivery_incoterms", "DAP", None, "", 1),
    },
}
DOCUMENTS = [("a.txt", "datasheet"), ("b.txt", "datasheet"), ("rfp.txt", "rfp")]


def read_line(line):
    return [(hit.param_key, hit.raw) for hit in page_hits(CATALOGUE, line)]


@pytest.mark.parametrize("line, sides", [
    ("Dimensions (W × H × D) 6058 × 2896 × 2438 mm", ("6058", "2438", "2896")),
    ("Dimensions (W*D*H) 6,058*2,438*2,896 mm", ("6,058", "2,438", "2,896")),
    ("Dimensions (D x W x H): 1200 x 2000 x 2200 mm", ("2000", "1200", "2200")),
    ("Dimensions (H x W x L): 2896 x 2438 x 6058 mm", ("6058", "2438", "2896")),
])
def test_dimensions_follow_the_written_order(line, sides):
    keys = ("container_length", "container_width", "container_height")
    assert read_line(line) == list(zip(keys, sides))


@pytest.mark.parametrize("line, expected", [
    ("Ingress Rating IP55", [("ingress_protection", "IP55")]),
    ("Protection level IP55 C4", [("ingress_protection", "IP55")]),
    ("Ingress protection IP66 (PCS) / IP54 (Cabinet)",
     [("ingress_protection", "IP66"), ("ingress_protection", "IP54")]),
    ("Weight 45 t", [("container_weight", "45")]),
    ("Container weight ≤ 34.5 t ≤ 29.5 t",
     [("container_weight", "34.5"), ("container_weight", "29.5")]),
    ("Max. altitude 2000 m (optional: 4000 m)", [("site_altitude", "2000")]),
    ("2/4-hour energy storage solution",
     [("discharge_duration", "2"), ("discharge_duration", "4")]),
    ("Operational duration 2-6 hours",
     [("discharge_duration", "2"), ("discharge_duration", "6")]),
    ("Weight ~33 T", [("container_weight", "33")]),
    ("Operating ambient temperature -25 °C - 45 °C",
     [("ambient_temp_min", "-25"), ("ambient_temp_max", "45")]),
    ("Grid frequency 60Hz(55~65Hz)", [("grid_frequency", "60")]),
    ("Rated AC power 3000 kVA 2000 kVA",
     [("pcs_rated_power", "3000"), ("pcs_rated_power", "2000")]),
    ("Communication interfaces CAN, IEC61850", [("comm_protocol", "CAN, IEC61850")]),
])
def test_wording_seen_in_datasheets(line, expected):
    assert read_line(line) == expected


@pytest.mark.parametrize("line", [
    "Dimensions: 6058 x 2438 x 2896 mm",  # the order is not written
    "Cooling Liquid cooling+Forced air cooling",
    "Weight of the control cabinet: 40 kg",
    "Grid frequency: 50/60 Hz",       # both: nothing to guess
    "The cooling can be liquid or air",
    "Container weight: to be defined",
    "Noise level: see chapter 5",
    "The system can operate with CANopen",
    "Module nominal capacity 50 kWh",  # a part, not the container
    "PCS cabinet dimensions (L x W x H): 900 x 800 x 700 mm",
])
def test_unclear_lines_give_nothing(line):
    assert page_hits(CATALOGUE, line) == []


@pytest.mark.parametrize("page, expected", [
    ("IP54-except chiller\nDegree of protection\nIP66-battery",
     [("ingress_protection", "IP54"), ("ingress_protection", "IP66")]),
    ("Container dimensions\n6000x2800x2400\n(W x H x D)(mm)",
     [("container_length", "6000"), ("container_width", "2400"), ("container_height", "2800")]),
    ("Transformer dimensions\n6000x2800x2400\n(W x H x D)(mm)", []),
    ("Anti-corrosion C4\nDegree of protection\nsee drawing", []),
])
def test_value_on_the_lines_next_to_the_label(page, expected):
    hits = page_hits(CATALOGUE, page)
    assert [(hit.param_key, hit.raw) for hit in hits] == expected
    flat = page.replace("\n", " ")
    assert all(hit.quote in flat for hit in hits)


@pytest.mark.parametrize("line, expected", [
    ("System Capacity (kWh) 5016", [("container_energy_capacity", "5016")]),
    ("Protection Class IP55", [("ingress_protection", "IP55")]),
    ("Communication Type RS485/CAN/Ethernet", [("comm_interface", "RS485, Ethernet, CAN")]),
    ("Altitude (m) ≤4000", [("site_altitude", "4000")]),
    ("Aux. Power Consumption (kW, peak, incl. HVAC) 40", [("aux_power_demand", "40")]),
    ("Dimension (W*D*H mm,w/o inverter) 6058*2438*2896",
     [("container_length", "6058"), ("container_width", "2438"), ("container_height", "2896")]),
    ("DC Voltage Range (Vdc) 1164~1497", [("container_dc_voltage_max", "1497")]),
    ("DC voltage range 1164 V ~ 1497 V", [("container_dc_voltage_max", "1497")]),
    ("DC Voltage Range 1040-1500 Vdc", [("container_dc_voltage_max", "1500")]),
])
def test_table_labels(line, expected):
    assert read_line(line) == expected


@pytest.mark.parametrize("line", [
    "Aux. Power Consumption (kW) 40/55",  # which of the two is not known
    "System Capacity (kWh) 3344~5016",
    "Cell DC voltage range (V) 2.5~3.65",  # a part, not the container
    "DC Voltage Range 1164~1497",  # no unit anywhere
    "Dimension (excl. 1 m clearance) W*D*H 6058*2438*2896",
])
def test_unclear_table_lines_give_nothing(line):
    assert page_hits(CATALOGUE, line) == []


@pytest.mark.parametrize("line", [
    "AC voltage range 607 V ~ 759 V",
    "Nominal AC voltage 607 V - 759 V",
    "Auxiliary supply voltage 380 V to 480 V",
])
def test_a_range_is_not_a_nominal_voltage(line):
    assert page_hits(CATALOGUE, line) == []


def _as_tuple(v):
    condition = ";".join(f"{name}={value}" for name, value in v["condition"].items())
    return v["key"], v["raw"], v["unit"], condition, v["page"]


@pytest.mark.parametrize("name", EXPECTED)
def test_finds_the_written_values_and_nothing_else(tmp_path, name):
    text = {"a.txt": DATASHEET_A, "b.txt": DATASHEET_B, "rfp.txt": RFP}[name]
    (tmp_path / name).write_text(text, encoding="utf-8")
    found = {_as_tuple(v) for v in find_values(tmp_path / name)}
    assert found - EXPECTED[name] == set(), "invented or wrong"
    assert EXPECTED[name] - found == set(), "missed"


def test_every_default_rule_has_keywords_and_an_answer():
    assert all(rule.keywords for rule in CATALOGUE.values())
    assert {row[0] for rows in EXPECTED.values() for row in rows} == set(CATALOGUE)


def test_own_rules():
    rules = load_rules([{"key": "mass", "type": "number", "unit": "kg", "keywords": ["Mass"]}])
    assert [(hit.param_key, hit.raw) for hit in page_hits(rules, "Mass 12 kg")] == [("mass", "12")]


def test_table_rows_keep_only_a_label_with_one_value():
    table = SimpleNamespace(page=2, columns=["Product name", "X-1"], rows=[
        ["System > Weight", "42 000 kg"],
        ["General", None],                       # a heading
        ["Weight", "40 t", "45 t"],              # two models: which one is not known
        ["Dimension\n(W*H*D)", "", "10 mm"],
    ])
    assert label_value_rows([table]) == {2: [
        ("", "Product name X-1"), ("System", "Weight 42 000 kg"),
        ("", "Dimension (W*H*D) 10 mm"),
    ]}


def test_tables_add_to_the_text_without_repeating_it():
    page = "Nominal AC voltage 690 V\nWeight\n(see table)"
    rows = [("", "Nominal AC voltage 690 V"), ("System", "Weight 42 000 kg"),
            ("Battery cell", "Weight 5 kg")]  # a part, not the container
    values = search_pages(CATALOGUE, lambda number: page if number == 1 else None, {1: rows})
    assert [(v["key"], v["raw"], v["quote"], v["source"]) for v in values] == [
        ("container_ac_voltage", "690", "Nominal AC voltage 690 V", "text"),
        ("container_weight", "42 000", "Weight 42 000 kg", "table"),
    ]


def _values_of(tmp_path, text):
    (tmp_path / "manual.txt").write_text(text, encoding="utf-8")
    return {(v["key"], v["raw"]) for v in find_values(tmp_path / "manual.txt")}


def test_a_warning_threshold_is_not_a_noise_level(tmp_path):
    assert _values_of(tmp_path, "If the noise level is greater than 70 dBA, wear earplugs.\n") == set()
    assert _values_of(tmp_path, "Noise level < 75 dBA\n") == {("noise_level", "75")}


def test_an_air_duct_is_not_a_cooling_type(tmp_path):
    text = "Check the air duct of the cooling system.\nThe cooling air inlet hole of the pump.\n"
    assert _values_of(tmp_path, text) == set()
    assert _values_of(tmp_path, "Cooling system: forced air\n") == {("cooling_type", "air")}


def test_the_length_of_a_rope_is_not_a_dimension(tmp_path):
    assert _values_of(tmp_path, "Sling Wire rope, length >8 m, diameter 47 mm\n") == set()


def test_the_table_of_a_light_part_gives_no_container_values(tmp_path):
    part = "table 2-5 AB200 parameters\nWeight 85 kg\nDegree of protection IP 66\n"
    system = "2.4 System\nWeight 42500 kg\nDegree of protection IP 55\n"
    assert _values_of(tmp_path, part + system) == {("container_weight", "42500"),
                                                   ("ingress_protection", "IP 55")}


def test_a_light_weight_without_a_table_caption_is_kept(tmp_path):
    assert ("ingress_protection", "IP 66") in _values_of(
        tmp_path, "Weight 85 kg\nDegree of protection IP 66\n")


def test_a_tolerance_is_not_the_value(tmp_path):
    for written in ("43000±50 kg", "43000 kg ± 50 kg", "43000 kg ±5%"):
        found = _values_of(tmp_path, f"table 2-1 Invented system\nWeight {written}\n"
                                     "Degree of protection IP 55\n")
        assert found == {("container_weight", "43000"), ("ingress_protection", "IP 55")}, written


def test_the_quote_keeps_the_tolerance(tmp_path):
    (tmp_path / "manual.txt").write_text("Weight 43000±50 kg\n", encoding="utf-8")
    assert [v["quote"] for v in find_values(tmp_path / "manual.txt")] == ["Weight 43000±50 kg"]


def test_a_temperature_with_a_tolerance_is_not_an_ambient_limit(tmp_path):
    assert _values_of(tmp_path, "Ambient temperature 25±5 °C\n") == set()


def test_wiring_is_not_a_power_demand(tmp_path):
    text = "Auxiliary power demand: AC 400 V, 3P5W\n"
    assert ("aux_power_demand", "5") not in _values_of(tmp_path, text)


def test_a_value_marked_as_of_a_part_is_left_out(tmp_path):
    text = ("Ingress protection (Pack) IP67\n"
            "Operating temperature 5 °C to 45 °C (Battery compartment Interior)\n")
    assert _values_of(tmp_path, text) == set()
    assert _values_of(tmp_path, "Ingress protection IP55\n") == {("ingress_protection", "IP55")}


def test_two_ratings_on_a_line_are_left_to_the_engineer(tmp_path):
    found = _values_of(tmp_path, "Ingress protection IP55 / IP67 (pack)\n")
    assert found == {("ingress_protection", "IP55"), ("ingress_protection", "IP67")}


def test_an_auxiliary_voltage_is_not_the_ac_voltage_of_the_unit(tmp_path):
    for written in ("AC voltage of auxiliary supply 480 VAC", "AC voltage hazard: exposure to 480 VAC"):
        assert ("container_ac_voltage", "480") not in _values_of(tmp_path, written + "\n"), written
    assert ("container_ac_voltage", "690") in _values_of(tmp_path, "AC voltage 690 V, no auxiliary\n")


def test_a_section_of_a_part_gives_no_container_values(tmp_path):
    part = "2.4.2 HV box\nSupporting CAN communication\n"
    next_page = "\fProtection class IP55\n3 Storage and handling\nCooling system: liquid\n"
    assert _values_of(tmp_path, part + next_page) == {("cooling_type", "liquid")}


def test_the_section_of_a_part_is_carried_over_one_page_only(tmp_path):
    text = "2.4.1 Battery Pack\n\fNo heading here\n\fProtection class IP55\n"
    assert _values_of(tmp_path, text) == {("ingress_protection", "IP55")}


def test_the_captioned_table_of_a_part_gives_no_container_values(tmp_path):
    part = "Table4 Invented Cluster Parameters\nNominal capacity 2*400 kWh\n"
    system = "2.5 System\nNominal capacity 5000 kWh\n"
    assert _values_of(tmp_path, part + system) == {("container_energy_capacity", "5000")}


def test_a_heading_that_only_mentions_a_part_changes_nothing(tmp_path):
    for heading in ("6.3 Cable connection of the battery rack",
                    "Table 2 Container and rack parameters"):
        found = _values_of(tmp_path, f"{heading}\nProtection class IP55\n")
        assert found == {("ingress_protection", "IP55")}, heading
