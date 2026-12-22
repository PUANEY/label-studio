import { mzsKeys as compatibilityKeys } from "./hooks";
import { deriveMzsScope, mzsKeys, scopeMzsKey } from "./keys";

it("keeps the hook export and legacy key shapes compatible", () => {
  expect(compatibilityKeys).toBe(mzsKeys);
  expect(mzsKeys.all).toEqual(["mzs"]);
  expect(mzsKeys.projects({ page: 2 })).toEqual(["mzs", "projects", { page: 2 }]);
  expect(mzsKeys.binding(42)).toEqual(["mzs", "project", 42, "model-binding"]);
  const projectKey = mzsKeys.project(42);
  expect(scopeMzsKey(projectKey)).toBe(projectKey);
});

it("derives a stable org/user prefix for scoped keys", () => {
  const scope = deriveMzsScope({ organization_id: 7, user_id: 3 });
  expect(deriveMzsScope(undefined)).toBeUndefined();
  expect(scopeMzsKey(mzsKeys.all, scope)).toEqual(["mzs", "scope", 7, 3]);
  expect(scopeMzsKey(mzsKeys.policy(42), scope)).toEqual(["mzs", "scope", 7, 3, "project", 42, "prelabel-policy"]);
  expect(scopeMzsKey(mzsKeys.policy(42), deriveMzsScope({ organization_id: 8, user_id: 3 }))).not.toEqual(
    scopeMzsKey(mzsKeys.policy(42), scope),
  );
});
