import assert from "node:assert/strict";
import { test } from "node:test";
import {
  FARBSCHEMA_STARTSKRIPT,
  STANDARD_FARBSCHEMA,
  farbschemaAusSpeicher,
  istFarbschema,
} from "../lib/theme.ts";

test("Farbschema: Standard, Gültigkeit, Startskript", () => {
  assert.equal(STANDARD_FARBSCHEMA, "graphit");
  assert.equal(farbschemaAusSpeicher("nachtwald"), "nachtwald");
  assert.equal(farbschemaAusSpeicher("rosa"), "graphit");
  assert.equal(farbschemaAusSpeicher(null), "graphit");
  assert.equal(istFarbschema("graphit"), true);
  assert.equal(istFarbschema(3), false);
  assert.match(FARBSCHEMA_STARTSKRIPT, /af-farbschema/);
  assert.match(FARBSCHEMA_STARTSKRIPT, /try\{/);
});
