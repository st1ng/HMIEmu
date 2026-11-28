"""Names of the chassis codes (BMW's development series, `EBR=G30` in the PSdZ database) that `scan` reports for a cluster or HUD part
(docs/PSDZ.md, section 7).  The codes come from the database; the names are the public model names of the codes, written here (the database
has none) and checked against the chassis table of IDEmu where it has the code.  A code without a name is reported with the code alone.
"""

CHASSIS = {
    # BMW F series
    'F01': '7 Series', 'F02': '7 Series long wheelbase', 'F03': '7 Series Protection', 'F04': 'ActiveHybrid 7', 'F06': '6 Series Gran Coupe',
    'F07': '5 Series Gran Turismo', 'F10': '5 Series Sedan', 'F11': '5 Series Touring', 'F12': '6 Series Convertible', 'F13': '6 Series Coupe',
    'F15': 'X5', 'F16': 'X6', 'F18': '5 Series Sedan long wheelbase (China)', 'F20': '1 Series 5-door', 'F21': '1 Series 3-door',
    'F22': '2 Series Coupe', 'F23': '2 Series Convertible', 'F25': 'X3', 'F26': 'X4', 'F30': '3 Series Sedan', 'F31': '3 Series Touring',
    'F32': '4 Series Coupe', 'F33': '4 Series Convertible', 'F34': '3 Series Gran Turismo', 'F35': '3 Series Sedan long wheelbase (China)',
    'F36': '4 Series Gran Coupe', 'F39': 'X2', 'F40': '1 Series (2019)', 'F44': '2 Series Gran Coupe', 'F45': '2 Series Active Tourer',
    'F46': '2 Series Gran Tourer', 'F48': 'X1', 'F49': 'X1 long wheelbase (China)', 'F52': '1 Series Sedan (China)', 'F80': 'M3 Sedan',
    'F82': 'M4 Coupe', 'F83': 'M4 Convertible', 'F85': 'X5 M', 'F86': 'X6 M', 'F87': 'M2 Coupe', 'F90': 'M5', 'F91': 'M8 Convertible',
    'F92': 'M8 Coupe', 'F93': 'M8 Gran Coupe', 'F95': 'X5 M', 'F96': 'X6 M', 'F97': 'X3 M', 'F98': 'X4 M',
    # BMW G series
    'G01': 'X3', 'G02': 'X4', 'G05': 'X5', 'G06': 'X6', 'G07': 'X7', 'G08': 'iX3', 'G09': 'XM', 'G11': '7 Series', 'G12': '7 Series long wheelbase',
    'G14': '8 Series Convertible', 'G15': '8 Series Coupe', 'G16': '8 Series Gran Coupe', 'G20': '3 Series Sedan', 'G21': '3 Series Touring',
    'G22': '4 Series Coupe', 'G23': '4 Series Convertible', 'G26': '4 Series Gran Coupe', 'G28': '3 Series Sedan long wheelbase (China)',
    'G29': 'Z4', 'G30': '5 Series Sedan', 'G31': '5 Series Touring', 'G32': '6 Series Gran Turismo', 'G38': '5 Series Sedan long wheelbase (China)',
    'G42': '2 Series Coupe', 'G60': '5 Series Sedan', 'G61': '5 Series Touring', 'G70': '7 Series', 'G80': 'M3 Sedan', 'G81': 'M3 Touring',
    'G82': 'M4 Coupe', 'G83': 'M4 Convertible', 'G87': 'M2 Coupe',
    # BMW i
    'I01': 'i3', 'I12': 'i8 Coupe', 'I15': 'i8 Roadster', 'I20': 'iX',
    # MINI
    'F54': 'MINI Clubman', 'F55': 'MINI 5-door', 'F56': 'MINI 3-door', 'F57': 'MINI Convertible', 'F60': 'MINI Countryman',
    # Toyota (built on a BMW platform, with a BMW development code)
    'J29': 'Toyota GR Supra',
    # Rolls-Royce
    'RR4': 'Rolls-Royce Ghost', 'RR5': 'Rolls-Royce Wraith', 'RR6': 'Rolls-Royce Dawn', 'RR11': 'Rolls-Royce Phantom',
    'RR12': 'Rolls-Royce Phantom Extended', 'RR31': 'Rolls-Royce Cullinan',
}


def name(code):
    """The model name of a chassis code, or None."""
    return CHASSIS.get(code)


def describe(codes):
    """[{"chassis": code, "name": model name or None}] for the codes, in the order of the codes."""
    return [{'chassis': c, 'name': CHASSIS.get(c)} for c in codes]
