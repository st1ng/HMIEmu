# Finding cluster and HUD units in a PSdZ folder

HMIEmu reads firmware only from the user's own PSdZ data folder. This document describes how cluster and head-up display (HUD) units are found
in it and how their files are laid out and unpacked. The reading code is `hmiemu/psdz.py` (database and containers) and `hmiemu/setup/` (unpackers).
Nothing of the data is copied into the repository; unpacked images are written to the work folder only.

Terms: **PSdZ data** is the programming data set of BMW's service software (a folder tree). **ECU** is a control unit. **SWFL** is the container
format of one software unit (flash data of an ECU). **KIS** is the database in the data set that says which units belong to which part family and
vehicle series. **HSQLDB** is the database engine (a Java database) whose files KIS uses.

## 1. Which PSdZ data has cluster units

- The cluster and HUD units exist only in a **full** PSdZ data set. The reduced copies made for other purposes (subsets for iDrive head units) do not
  contain them. Two full sets were used: a 2018 one (older software versions of the F, G and early MINI units) and a 4.59.40 set (newer versions, and the
  G-series, MINI digital and 2019-on units). The 4.59.40 set exists as a solid archive; taking the cluster units out of it takes one pass over the archive
  (about an hour); keep a list of wanted files and extract once.
- PSdZ covers the F, G and I series. **E-series flash data is not in it** (older SP data files of another format).

## 2. Layout

    <psdzdata>/kiswb/<series>/KIS.data            the KIS database of one vehicle series (HSQLDB)
    <psdzdata>/swe/swfl/swfl_<number>.bin.<version>   a software unit
    <psdzdata>/swe/swfl/  the .xml description of the same unit lies next to the binary

`<number>` is 8 hexadecimal digits (for example `0000668e`), `<version>` has three groups of three digits (for example `005_010_007`). Boot loader units have the file name prefix `btld_`
(for example `btld_00001106`); the flash loader (`flsl`) and other kinds are described the same way (their prefix was not recorded). Series folders seen: `F020`
(F20 / F30), `F056` (MINI F5x / F60) and `S15A` (G11, G12, G30, G31, G32, G38, with the 2019-on updates). `IC_B-G4_5` is listed in the S15A and S18A databases; `F010` holds the
F10 data (`KOMBI-FPK_BO`, run as a variant of `bmw-6wb`; `HUD-03`). `S18T` is the Toyota GR Supra's series; it is not in BMW's data set (see section 8).

## 3. Reading KIS without the database driver

KIS.data is the text file of the HSQLDB database. HMIEmu reads it directly instead of loading the Java driver: the file is scanned for the rows of the cluster
and HUD part families and the rows that link them to units. The relevant lines are the ones carrying the **SWFL number and version** (the value rows that the
tool recognises by their field "wert 8" in the lab record). For each part family the scan reports its variants (logistic names) and, per variant, the units with
kind, id, version, file path, and whether the file is present in the folder. A unit listed in KIS but missing on disk is reported with `"present":false`.

An alternative that the lab used for checking is a 20-line JDBC query tool with the public HSQLDB jar; it is only a development aid and not part of HMIEmu.

Part families to look for (the **logistic names** of the units' ECUs; the units sit under the diagnostic address 0x60 for clusters; the HUD ECU `HUD-03` has 0x3D):

| part family (logistic name) | family id | notes |
|---|---|---|
| `KOMBI-MINI_M` | `mini-f5x-hud` | MINI F54..F60, option 6WA; the 2018 data has it |
| `KOMBI-MINI_B` | `mini-f5x-basic` | MINI F54..F60 basic cluster; variants `KOMBI-MINI_B-KOMBI-ASIA_BENZIN_RD` (and `-ASIA_DIESEL_RD`, `-ASIA_BEN_JCW_RD`), `-BAS_AS_B5_JCW`, `-BAS_EC_B5_JCW`; units 23c0 (application, 2.5 MB flash image from 0x78000), 23c2 (texts), 23c3 / 23c4 (graphics; the Asian build has a 16 MB external part), boot loader 23bf; there is no `flsl` unit |
| `KOMBI-NSI_B_01` | `bmw-nsi-basic` | BMW i3 (I01) basic cluster, Nippon Seiki; variants `KOMBI-NSI_B_01-KOMBI-KI_MCV_ASIA` (units 23b0, 23b2, 23b4) and `-KOMBI-US` (alias `-KOMBI-ECE`; units 23b1, 23b2, 23b3); boot loader 237a; code at 0x40000 and 0x100000, texts (with code) at 0x01000000, graphics at 0x01100000 |
| `KOMBI-JCI_B_01` | `bmw-jci-basic` | F25 (X3) / F2x basic cluster of Johnson Controls; variants `KOMBI-JCI_B_01-KOMBI-F25_LL_B5`, `-F25_US_D6_U`, `-F2X_JP_B5_F`; units 0e4f (FR application, 0x40000 and 0x100000), 0e50 (FR code and texts in the external flash, 0x10010000), 0e51 (data flash 0x14C000), 0e52 (HMI tables, 0x10190000), 0e4e (flash loader), JP: 10b3 / 10b4 / 10b5 |
| `KOMBI-CT_M_01` | `bmw-f3x-6wa` | Continental; hardware variant codes 000009C4 (without HUD) and 00000B05 (with HUD) select the software set. For 000009C4 use variant `ct-m-01-no-hud` (110e, 1114, 1111, 110b, 1117) |
| `KOMBI-CT_M_02` | `bmw-f3x-6wa` (variant `ct-m-02`) | Continental, F8x M, with HUD; units 25a5..25a9 (FR 25a5 / 25a9 / 25a7, ARM 25a6 / 25a8); set-up recipe `hmiemu/families/bmw_f3x_6wa/recipe.py` |
| `KOMBI-FPK_BO03` | `bmw-6wb` | F2x / F3x, Bosch; a hardware variant "with HUD" (00003EF0) exists. `KOMBI-FPK_BO` (F10 / F25; units 16e5..16e9, set up as the variant "f10" of the same family, see [families/bmw-6wb.md](families/bmw-6wb.md) section 12) is the F10 / F25 one |
| `KOMBI-L6BO` | `bmw-6wb` | F01 / F10 era "IK High", Bosch; variants `KOMBI-L6BO-KOMBI-IK_HIGH_LL_B`, `..._LL_B_P`, `..._LL_D`; units 03c1, 0413 (function processor) and 03c2, 03c4, 03c3 (graphics unit; set up as the variant "l6", see [families/bmw-6wb.md](families/bmw-6wb.md) section 13; the unit 03c3 exists in several versions, the part's is 006_041_000, not the newest) |
| `KOMBI-RRBO01` | `bmw-6wb` | Rolls-Royce cluster with HUD (Ghost, Wraith, Dawn period), Bosch; variants `KOMBI-RRBO01-KOMBI-IK_RR_LL_HUD`, `..._IK_RR5_LL_HUD`, `..._IK_RR6_LL_HUD` (the same units); units 071c, 071a (function processor) and 071d, 071b, 0719 (graphics unit; set up as the variant "rr", see [families/bmw-6wb.md](families/bmw-6wb.md) section 14); 0718 (flash loader) and 082f (boot loader) are not needed |
| `IC_MID-G3_5` | `mini-digital` | "Instrumentenkombination Gen 3.5 Mini"; units 668a, 668e, 668f, 6690..6698 |
| `IC_MID-JCI` | `g30-mid` | "IC MID Evo"; 48 variants in series S15A |
| `IC_HIGH-BO` (and `IC_HIGH-BO_M`) | `g30-high` | "IC High Evo mit / ohne HUD"; units 161b, 1975, 3313..3316 |
| `IC_RR-BO` | `rr-bo` | Rolls-Royce (cars RR11, RR12, RR21, RR22, RR31); two variants (RR11_LL, RR11_LL_T) with the same units 51d6..51d9 |
| `IC_MID-BO_G4` | `supra-mid` | Toyota GR Supra (chassis J29, series S18T; Bosch); variants `IC_MID-BO_G4-IC-APIX_HUD`, `-APIX_NO_HUD`, `-OABR_NO_HUD` (the same units); units 5ffb (function processor), 5ffc, 5ffd, 5ffe (graphics unit), boot loader 5ab0, flash loader 5ffa |
| `KOMBI-FPK_BO02` | `bmw-i8` | BMW i8 (I12 coupe, I15 roadster; variant `KOMBI-FPK_BO02-KOMBI-IK_FPK`); units 2375 (function processor), 2376 (INTEGRITY kernel and HMI), 2377 (assets) |
| `IC_B-G4_5` | `g-basis-g45` | "GEN4.5 Basis", series S15A and S18A; units 5d42..5d49, boot loader 5d40 |
| `HUD-03` | `hud-03` | F07, F10, F11, F12, F13, F25 (variants `HUD-03-HUD-F07_LL`, `-F12_F13_LL_FC`, `-F25_LL`); the application is unit 0705, the boot loader 0704; the unit is the separate head-up display control unit |
| `KOMBI-CT_M_RD1`, `IC_BASIS-CT`, `IC_HIGH-BO_G4_1`, `IC_G5-BOX` | none | see [families/other.md](families/other.md) |
| `KOMBI-CT_M_RD1`, `KOMBI-CT_B_RD1`, `IC_BASIS-CT` | `ct-halo` | the "Halo" chip (Cortex-M4 and Cortex-A5, INTEGRITY); units 3c42..3c56 (boot loaders 3c42, 3c4b, 3c51), 410a..410f; the unit set per part is `hmiemu/families/ct_halo/recipe.py`. Units have two code segments (M4: 0x1880C000, 0x18FE0000) or one (A5: 0x190C0000) and flash windows from 0x20000000: unpack with `--parts` |
| `HUD-03`, `IC_HIGH-BO_G4_1`, `IC_G5-BOX`, `IC_RR-BO`, `KOMBI-FPK_BO` | none | see [families/other.md](families/other.md) |

For each family the software units that make up the unit, with their roles and target addresses, are in the family's document (section 1 of each). A
variant is a set of units chosen by the vehicle series and hardware; the newest version of each unit is the default (`--variant name` picks another).

## 4. Unpacking a SWFL

A SWFL unit is **a row of flash segments**. Its description file (XML next to the binary) lists for every segment (`FLASH-SEGMENT`):

- where the segment lies in the file (`SOURCE-START-ADDRESS`, `SOURCE-END-ADDRESS`),
- where it goes in the ECU (`TARGET-START-ADDRESS`, `TARGET-END-ADDRESS`),
- whether it is compressed (`COMPRESSION-STATUS`: `COMPRESSED` or not), and the method.

Compression is **NRV**, which is the NRV2B method of the UCL library (an 8-bit bit buffer). HMIEmu ships its own small decompressor (written from the public
description, in `hmiemu/setup/`), built with the C compiler at set-up. A decompressor that treats a whole file as compressed blocks is right for units whose segments are
all compressed and **wrong for mixed units**: for example the MINI's FR unit `swfl_000023cb` alternates raw and compressed segments, so it must be unpacked segment by segment.

The unpacker writes **one flat image** from the lowest target address to the highest and prints the base address to load it at. Gaps between segments are filled with a fill byte
(default 0xFF, the erased state of flash). Two modes matter:

- **Whole unit** (default): the flat image. It refuses above 512 MB.
- **Parts**: every run of adjoining segments becomes its own file named by its start address. Needed for units whose segments lie gigabytes apart (the 2019-on 12.3" cluster, see
  [families/other.md](families/other.md)). Not needed for the families HMIEmu runs.

Units for several families interleave in one flash region (for example the MINI cluster's three ARM units 23c8, 23cc and 23ca, the G30 High's 3314 and 3315): the set-up step overlays
each unit at its own target address.

## 5. Containers inside units

After the segments are unpacked, some units are themselves containers. All of these are handled in `hmiemu/setup/`; the layouts are in the family documents.

| container | where | layout |
|---|---|---|
| Candera asset library | `mini-digital` 6691, 6692's file 0012, `g30-mid` 3319 and 331a files, `g30-high` 3316 | magic bytes `CE 51`; at 0x80 a table of 26 sections, each {type, index offset, data offset, size}. No bitmaps in the NOR library: pictures come from the NAND content |
| NAND content (`mini-digital` 6692 / 6696) | the unit's unpacked image (32 MB) | bytes `01 01 03 03`, a count, entries {id u16, blocks u16, size u32, 0 u32} big-endian, data from the second 128 KB block on; the boot loader writes it to NAND. Files inside: IVF video (VP8), one Candera library |
| NAND area (`g30-mid` 331a) | the unit's unpacked image (32 MB) | block 0 is a table (bytes `01 00 02 03`, 9 files), then the files: five VP8 clips in IVF files, one "MX6D" file, three Candera libraries |
| NORboot (`g30-high` 3314 at flash 0xDC580000) | inside the unit | magic "NORboot", then 24-byte records {offset, load address, packed size, size, size in memory, flags}; every section is one raw LZ4 block; holds the INTEGRITY kernel and three address spaces |
| GSS_HMI_NAND (`g30-high` 3316) | the unit | five Candera libraries stored by the flash loader as files in NAND, not NOR content |
| VxWorks standalone symbol table (`bmw-6wb` 3e5b) | inside the application image | 17,244 names; used for symbol-aware logs |

**Flash address versus physical address.** The unit descriptions use the ECU's flash address space. For the i.MX6 clusters the NOR flash is seen at the processor's window 0x08000000;
the offset to subtract is per family: the `g30-high` family subtracts 0xD4000000 (flash 0xDC000000 = physical 0x08000000); the `mini-digital` and `g30-mid` units are given directly in
the physical address of their window (0x08180000, 0x08220000...). See each family document.

## 6. Versions

- Several versions of one unit can be present; `scan` lists each. Early work used the 2018 versions; for `g30-high` both 004_039_004 (2018) and 005_010_007 (latest) boot
  identically, the patches being found by pattern.
- For the 2019-on units (`IC_HIGH-BO_G4_1`, version 160_002_002) and `IC_B-G4_5` the PSdZ folder must be the 4.59.40 one.
- The `scan` event reports `"support":"none"` for units of no family; see [INTERFACE.md](INTERFACE.md).

## 7. Which cars a part is built into

The internal names of the parts (`IC_HIGH-BO`, `KOMBI-MINI_M`, ...) say nothing about the car. The KIS database does: each usage of a part (a row of the
table `LOGISTISCHEVERWENDUNG`, one per I level and part name) carries the id of a **usage condition** (`EINSATZBEDINGUNG.BEDINGUNG`), a boolean text:

    ((((S610)+-(S7GY/S6WB))))+(T7H61/T7H62/T7H63)         option 610 and not (7GY or 6WB), and one of three vehicle type keys
    (TYP_ENTW_BEZ=F54/TYP_ENTW_BEZ=F55)+((TYP_MARKE=MI)+TYP_KRAFTST=KS_B)       chassis F54 or F55, brand MINI, petrol

`/` is or, `+` is and (binds tighter), `-` is not. The atoms: **a vehicle type key** `T7H61` (the letter T and the 4 characters of the VIN's type key,
`FAHRZEUGTYP.NAME`; its row says `EBR=G30` in `TYPMERKMALE`, the chassis code), **`TYP_ENTW_BEZ=G30`** (the chassis code itself, in the newer rows), `TYP_MARKE=MI`
(the brand: BM, MI, RR, BI), options `S610` (the option list of the car; the database does not name them) and other type properties (`TYP_LAND`, `TYP_KRAFTST`,
`TYP_HYBRID`, ...). `psdz.condition_chassis` evaluates the text to the set of chassis codes the part can be built into; an atom that is no chassis, key or brand limits nothing,
so the result is an upper bound (an option or a market may leave out a car that has the chassis). `psdz.read_all(files, cars=True)` returns it per part name; `scan` puts it in the
event as `cars` of each variant and family (names of the codes: `hmiemu/families/vehicles.py`, public model names, the database has none). It is read in the same pass as the units
(the whole 4.59.40 set, 8 GB, in 35 s). A part whose conditions name no chassis (`FALSE` or options only) has no `cars`.

From the 4.59.40 data (chassis codes; one family can take several variants with different cars):

| part family | family | cars |
|---|---|---|
| `KOMBI-MINI_M` (and `KOMBI-MINI_B`) | `mini-f5x-hud` | F54 Clubman, F55, F56, F57, F60 Countryman |
| `IC_MID-G3_5` | `mini-digital` | the same five MINI chassis |
| `KOMBI-CT_M_01` | `bmw-f3x-6wa` | F20-F23, F30-F36, F45, F46, F48, F49, F52, F80, F87 |
| `KOMBI-FPK_BO03` | `bmw-6wb` | F20-F23, F30-F36, F80, F82, F83, F87, F88 |
| `IC_MID-JCI` | `g30-mid` | G01, G02, G08, G11, G12, G20-G23, G26, G28, G30, G31, G32, G38, G42, G80, G82, G83, G87, F90 |
| `IC_HIGH-BO` (`_M`) | `g30-high` | G01, G02, G05, G07, G08, G11, G12, G14, G15, G30, G31, G32, G38 (`_M`: F90, F97, F98) |
| `IC_B-G4_5` | `g-basis-g45` | G20-G23, G26, G28, G29, G30, G31, G32, G42, G80-G83, G87, F40, F44, F90, G01, G02 (the "FSC IC BASIS GEN4.5" variant: F40, F44, G29) |
| `IC_HIGH-BO_G4_1` | none | 39 chassis from F40 to G87, the 2019-on 12.3 inch cluster |
| `KOMBI-FPK_BO` | none | F01-F03, F06, F07, F10-F13, F15, F16, F18 |
| `IC_BASIS-CT` | none | F90, G01, G02, G08, G11, G12, G20-G23, G28, G30, G31, G32, G38 |

The **Toyota GR Supra** (BMW code J29) is not in BMW's data set: the 4.59.40 data, subset and full archive alike, has 21 series
(F001 F010 F020 F025 F056 G045 G070 I001 I020 J001 K001 KE01 KS01 NA05 RR21 S15A S15C S18A U006 X001 XS01), the 2018 and 4.39.20 data have no more, and no chassis `J29` is in any
of them (the J codes there are J01, J03 and J05 of series J001). Its series **S18T** comes with Toyota's own edition of the service software (section 8). There the cluster is the part
`IC_MID-BO_G4` (three variants, all with the usage condition of chassis J29), family [`supra-mid`](families/supra-mid.md): the IC High platform, not the `IC_B-G4_5` basic cluster of its
platform sibling, the Z4 (G29).

So a G30 can have the IC High (`g30-high`), the IC Mid (`g30-mid`), the I-Kombi Basis (`IC_BASIS-CT`) or, later, the Gen 4.5 Basis, by option and year. Which one a given car has
needs its option list (the FA), which the VIN does not carry; IDEmu (`idemu/vin.py`) reads the same `FAHRZEUGTYP` table to turn the VIN's type key into a chassis, and has a chassis
name table (`idemu/catalog.py`), but nothing that ties a cluster to a car.

## 8. The Toyota GR Supra's data (series S18T)

The Supra's PSdZ data is not part of BMW's data set; it is installed with Toyota's edition of the service software for this car. That installer is a Windows Installer database with
cabinet files, and the data lies in it as an ordinary `psdzdata` folder (`kiswb/S18T`, `swe/...`, 12 GB) below the program's own folder. To take it out without installing: the database's
`File`, `Component` and `Directory` tables give every file's key in the cabinets, its name and its folder (the tables are column-wise, strings are numbers into the string pool; a cabinet
tool extracts the files under their keys). Only the files below `PSdZ/psdzdata` are needed; `scan` then lists one part, `IC_MID-BO_G4`, with chassis J29. The newest version of each unit
is present as a file (the database names nine older versions of each that are not).
