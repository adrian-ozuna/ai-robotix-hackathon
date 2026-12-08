# Spec: <title>

- **Beads ID:** `<bead-id>` (file name: `specs/<bead-id>-<slug>.md`)
- **Epic:** `<epic-id>` · **Architecture:** `notes/architecture.md` § <section>
- **Status:** draft | approved | implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
One paragraph: what this delivers and why it matters for the system / rubric.

## 2. Scope
**In:**
- …

**Out:**
- … (and which issue covers it instead, if any)

## 3. Interfaces
Modules and public functions/classes, with signatures:

```python
# reviewer/<module>.py
def function_name(arg: Type) -> ReturnType: ...
```

Files read / written (paths, formats), and data shapes (schemas from `reviewer/schemas.py`).

## 4. Behavior
- Rules and algorithm, step by step.
- Edge cases (empty folder, unreadable file, huge file, missing data, …).
- Error handling: how failures degrade (logged error, "Cannot be assessed"), never a crash.

## 5. Dependencies
- Upstream issues/specs this relies on: `<bead-id>` …
- Libraries used.

## 6. Acceptance criteria
- [ ] Testable criterion (usually: on the 5 starter papers, …)
- [ ] Offline unit tests pass (no API calls unless stated)

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_<module>.py` | … | … |

## 8. Open questions
- …
