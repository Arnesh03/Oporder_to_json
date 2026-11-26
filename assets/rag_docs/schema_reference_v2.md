# DB from Op Order — schema reference (v2)

The record is one JSON object with one key per table. `MetaData` is a single object;
every other table is an array of row objects. A table with no rows is present and empty,
never absent.

Attribute names are reproduced exactly as the specification writes them. Names containing
a space or a slash are closed up so they are addressable in code: `No of Phases` is
`NoOfPhases`, `Own/En` is `OwnEn`, `Location/Polygon` is `LocationPolygon`,
`Comd&Electr` is `ComdElectr`.

## MetaData

Cardinality: **object**

| Attribute | Type |
|---|---|
| `UnitName` | String |
| `PlayerName` | String |
| `OwnEn` | Int |
| `OpOrdNumber` | Int |
| `OpOrdInfo` | String |
| `Mission` | String |
| `NoOfPhases` | Int |
| `PrelimOps` | String |

## PrelimOpsInfo

Cardinality: **array**

| Attribute | Type |
|---|---|
| `UnitName` | String |
| `PrelimOps` | String |
| `Task` | Int |
| `TaskedUnit` | String |
| `DTG` | DTG |
| `Remarks` | String |

## PhaseInfo

Cardinality: **array**

| Attribute | Type |
|---|---|
| `UnitName` | String |
| `PhNumer` | Int |
| `Task` | Int |

## Tasking

Cardinality: **array**

| Attribute | Type |
|---|---|
| `Phaseno` | Int |
| `UnitName` | String |
| `Task` | Int |
| `RelatedTo` | String |
| `RelatedToPuropse` | String |
| `RelatedFrom` | String |
| `Objective` | String |
| `TimingType` | Int |
| `DTG` | DTG |
| `SuccessSignal` | String |
| `Formation` | Int |
| `StartLoc` | GRs |
| `Remarks` | String |

## Grouping

Cardinality: **array**

| Attribute | Type |
|---|---|
| `UnitName` | String |
| `Qty` | Int |
| `GroupedTo` | String |
| `Phaseno` | Int |
| `Duration` | Int |
| `FromDTG` | DTG |
| `ToDTG` | DTG |
| `DTG` | String |
| `GroupedUnit` | String |
| `Remarks` | String |

## AreaDefining

Cardinality: **array**

| Attribute | Type |
|---|---|
| `AreaType` | String |
| `Phaseno` | Int |
| `LocationPolygon` | Loc |
| `RelatedTask` | String |
| `DTG` | DTG |
| `Remarks` | String |

## UnitData

Cardinality: **array**

| Attribute | Type |
|---|---|
| `UnitName` | String |
| `Phaseno` | Int |
| `LocationPolygon` | Loc |
| `RelatedTask` | String |
| `DTG` | DTG |
| `Remarks` | String |

## SitInfo

Cardinality: **array**

| Attribute | Type |
|---|---|
| `UnitName` | String |
| `Ensit` | String |
| `OwnSit` | String |

## OwnSitInfo

Cardinality: **array**

| Attribute | Type |
|---|---|
| `UnitName` | String |
| `OwnSit` | String |
| `SubUnit` | String |
| `Task` | String |

## ComdElectr

Cardinality: **array**

| Attribute | Type |
|---|---|
| `HQName` | String |
| `PhNum` | String |
| `Loc` | String |
| `Remarks` | String |

## Coded values

The specification codes several attributes by number. A code list marked *open* may
contain values the specification does not list; the validator warns on those rather
than rejecting them.

- **Task** — `1` = In reserve, `2` = Capture, `3` = Provide Firebase  *(open)*
- **RelatedToPuropse** — `1` = Attack, `2` = In reserve  *(open)*
- **Duration** — `1` = Full, `2` = Phase  *(closed)*
- **TimingType** — `1` = DTG, `2` = NB  *(open)*
- **Formation** — `1` = 1 front, `2` = 2 front  *(open)*
- **OwnEn** — `1` = Blue, `2` = Red  *(closed)*
- **AreaType** — one of `FB`, `FUP`, `Objective`  *(open)*

## Known defects carried over from the specification

- PhNumer in PhaseInfo is spelled as the specification spells it (likely PhNumber).
- RelatedToPuropse in Tasking is spelled as the specification spells it (likely RelatedToPurpose).
- UnitData lists the same six attributes as AreaDefining; this looks like a copy-paste in the source document, and is reproduced exactly rather than guessed at.

These are reproduced rather than corrected so that this schema agrees with the
specification document other work is built against.
