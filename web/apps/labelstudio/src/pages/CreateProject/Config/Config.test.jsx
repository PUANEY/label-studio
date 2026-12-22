import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// The template is parsed with the browser's XML tools, and AsyncPage reads the bare `location` while it loads.
globalThis.location ??= window.location;
globalThis.XMLSerializer ??= window.XMLSerializer;
globalThis.DOMParser ??= window.DOMParser;

const ApiProviderModule = await import("../../../providers/ApiProvider");
const { ConfigPage } = await import("./Config");
const { TemplatesList } = await import("./TemplatesList");
const { getLocale, setLocale } = await import("@humansignal/core/lib/i18n");

const config =
  '<View><Image name="img" value="$image"/><RectangleLabels name="tag" toName="img"><Label value="Cat" background="#FF0000"/></RectangleLabels></View>';

describe("Labeling and template copy", () => {
  let locale;

  beforeEach(() => {
    locale = getLocale();
    setLocale("zh-CN");
  });

  afterEach(() => setLocale(locale));

  it("renders the text classification controls from the legacy labeling screen", () => {
    spyOn(ApiProviderModule, "useAPI").mockReturnValue({ callApi: mock(async () => ({})) });
    const textConfig =
      '<View><Text name="source" value="$text"/><Choices name="sentiment" toName="source"><Choice value="正面"/><Choice value="负面"/></Choices></View>';
    render(
      <MemoryRouter>
        <ConfigPage
          config={textConfig}
          columns={["other"]}
          project={{ id: 1 }}
          onUpdate={mock()}
          onSaveClick={mock()}
        />
      </MemoryRouter>,
    );

    for (const text of ["使用字段中的文本", "添加选项", "选项 (2)", "正面", "负面", "保存"]) {
      expect(screen.getByText(text)).toBeTruthy();
    }
    expect(screen.getByLabelText("数据字段名").value).toBe("$text");
    expect(within(screen.getByTestId("select-trigger-use-text-from-field--")).getByText("<手动设置>")).toBeTruthy();
  });

  it("translates built-in template metadata while passing the original recipe to selection", async () => {
    const recipe = { title: "Text Classification", group: "Natural Language Processing", config };
    spyOn(ApiProviderModule, "useAPI").mockReturnValue({
      callApi: mock(async () => ({ groups: [recipe.group], templates: [recipe] })),
    });
    const onSelectRecipe = mock();
    render(<TemplatesList onSelectRecipe={onSelectRecipe} />);

    expect(await screen.findByText("自然语言处理")).toBeTruthy();
    fireEvent.click(screen.getByText("文本分类"));
    expect(onSelectRecipe).toHaveBeenCalledWith(recipe);
    expect(screen.getByRole("button", { name: "创建自定义模板" })).toBeTruthy();

    act(() => setLocale("en-US"));
    expect(screen.getByText("Text Classification")).toBeTruthy();
  });
});

describe("Visual labeling setup", () => {
  let consoleError;
  let locale;

  beforeEach(() => {
    locale = getLocale();
    setLocale("en-US");
    spyOn(ApiProviderModule, "useAPI").mockReturnValue({ callApi: mock(async () => ({})) });
    consoleError = spyOn(console, "error");
    render(<ConfigPage config={config} columns={[]} project={{ id: 1 }} onUpdate={() => {}} />);
  });

  afterEach(() => setLocale(locale));

  it("translates the visual editor when the locale changes and keeps user labels and data bindings", () => {
    act(() => setLocale("zh-CN"));

    for (const text of [
      "标注界面",
      "浏览模板",
      "代码",
      "可视化",
      "预览",
      "配置数据",
      "<手动设置>",
      "每行输入一个标签，可一次添加多个标签",
      "添加",
      "标签 (1)",
      "Cat",
    ]) {
      expect(screen.getByText(text)).toBeTruthy();
    }
    expect(screen.getByLabelText("数据字段名").value).toBe("$image");

    act(() => setLocale("en-US"));
    expect(screen.getByText("Labeling Interface")).toBeTruthy();
    expect(screen.getByText("Cat")).toBeTruthy();
  });

  it("keeps the label colour picker a bare input inside its swatch", () => {
    expect(screen.getByLabelText("Color of Cat").parentElement?.tagName).toBe("LABEL");
  });

  it("draws the region border width as a small field", () => {
    const field = screen.getByLabelText("Width of region borders").closest("[data-size]");
    expect(field?.getAttribute("data-size")).toBe("small");
  });

  it("renders the manual data field without nesting a block in a paragraph", () => {
    expect(screen.getByLabelText("Data field name").closest("p")).toBeNull();
    const nesting = consoleError.mock.calls.filter((args) =>
      /validateDOMNesting|descendant of <p>/.test(String(args[0])),
    );
    expect(nesting).toEqual([]);
  });
});
