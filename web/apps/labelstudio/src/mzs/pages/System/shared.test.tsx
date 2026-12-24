import { render, screen } from "@testing-library/react";
import { getLocale, setLocale } from "../../i18n";
import { TableFooter } from "./shared";

const initialLocale = getLocale();

afterEach(() => {
  setLocale(initialLocale);
});

it("localizes the pagination controls in Chinese", () => {
  setLocale("zh-CN");
  render(<TableFooter total={25} page={1} pageSize={10} onPageChange={() => {}} onPageSizeChange={() => {}} />);

  expect(screen.getByRole("button", { name: "上一页" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "下一页" })).toBeInTheDocument();
  expect(screen.getByTestId("mzs-page-size")).toHaveTextContent("10 条/页");
});
