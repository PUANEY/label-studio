import { Assignee } from "./Assignee";
import { types } from "mobx-state-tree";

describe("Assignee preProcessSnapshot (FIT-1658)", () => {
  let ff;

  beforeEach(() => {
    ff = mockFF();
    ff.setup();
  });

  afterEach(() => {
    ff.reset();
  });

  it("embeds flat profile fields from API payload", () => {
    const row = Assignee.create({
      user_id: 42,
      id: 42,
      first_name: "Sam",
      last_name: "",
      email: "sam@example.com",
      username: "sam",
      last_activity: "",
      avatar: null,
      initials: "S",
      annotated: true,
      review: null,
      reviewed: false,
    });

    expect(row.email).toBe("sam@example.com");
    expect(row.firstName).toBe("Sam");
  });

  it("embeds nested user object when API provides user", () => {
    const row = Assignee.create({
      id: 9,
      user: {
        id: 9,
        first_name: "Rae",
        email: "rae@example.com",
        last_name: "Lee",
        username: "rae",
        lastActivity: "",
        avatar: null,
        initials: "RL",
      },
      annotated: true,
      review: null,
      reviewed: false,
    });

    expect(row.email).toBe("rae@example.com");
  });

  it("keeps repeated inline profiles in distinct task rows without duplicate User identifiers", () => {
    const Rows = types.model({ assignees: types.array(Assignee) });
    const repeatedProfile = () => ({
      id: 1,
      user: { id: 1, first_name: "Demo", last_name: "Annotator", username: "demo", email: "demo@example.test" },
      annotated: true,
      review: null,
      reviewed: false,
    });

    const rows = Rows.create({ assignees: Array.from({ length: 5 }, repeatedProfile) });

    expect(rows.assignees.map((assignee) => assignee.fullName)).toEqual(Array(5).fill("Demo Annotator"));
    expect(rows.assignees.map((assignee) => assignee.email)).toEqual(Array(5).fill("demo@example.test"));
  });

  it("keeps ID-only assignees renderable without a separately loaded users collection", () => {
    const row = Assignee.create(42);

    expect(row.id).toBe(42);
    expect(row.user.id).toBe(42);
    expect(row.fullName).toBe("");
  });
});
