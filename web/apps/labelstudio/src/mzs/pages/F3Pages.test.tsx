/**
 * F3 三个页面的渲染冒烟：模型仓库、数据集交付中心、全局任务中心。
 * 覆盖默认（管理员）、任务管理员（可看可绑、无接入按钮）与标注员（无权限）三条路径。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "@humansignal/ui";

globalThis.location ??= window.location;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

const I18nModule = await import("../i18n");
/** 共享进程里跑多个测试文件：用完恢复初始 locale，避免污染原生英文断言。 */
const initialLocale = I18nModule.getLocale();

const renderPage = async (node: React.ReactNode) => {
  window.localStorage.setItem("mzs.api.mode", "mock");
  const { resetMock } = await import("../api");
  resetMock();

  const { setLocale } = await import("../i18n");
  setLocale("zh-CN");

  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });

  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/"]}>
          <ToastProvider>{node}</ToastProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
};

describe("mzs F3 pages", () => {
  beforeEach(() => {
    spyOn(AuthProviderModule, "useAuth").mockReturnValue(authState as never);
  });

  afterEach(() => {
    window.localStorage.removeItem("mzs.api.mode");
    I18nModule.setLocale(initialLocale);
  });

  it("lists models with health, capabilities and the connect actions", async () => {
    const { ModelRegistryPage } = await import("./Models/ModelRegistryPage");
    await renderPage(<ModelRegistryPage />);

    expect(await screen.findByTestId("mzs-models-table")).toBeTruthy();
    expect(screen.getByText("YOLOv11n 目标检测模型（无 GPU · ONNX 跨平台）")).toBeTruthy();
    expect(screen.getByTestId("mzs-model-create")).toBeTruthy();
    expect(screen.getByTestId("mzs-model-check-11")).toBeTruthy();
    // 健康检查过期的模型给出提示；停用的模型单独标注。
    expect(screen.getByText("检查已过期")).toBeTruthy();
    expect(screen.getByText("已停用")).toBeTruthy();
    const filters = await screen.findByRole("group", { name: "模型仓库" });
    const card = filters.closest('[class*="ant-card"]');
    expect(card).not.toBeNull();
    expect(card).toContainElement(screen.getByTestId("mzs-models-table"));
  });

  it("hides the model access button from a manager without models.manage", async () => {
    const { ModelRegistryPage } = await import("./Models/ModelRegistryPage");
    const { setMockScenario } = await import("../api");
    const { queryClient } = await renderPage(<ModelRegistryPage />);
    await screen.findByTestId("mzs-models-table");

    setMockScenario("manager");
    queryClient.invalidateQueries({ queryKey: ["mzs"] });

    await waitFor(() => expect(screen.queryByTestId("mzs-model-create")).toBeNull());
    // 经理可以绑定项目。
    expect(screen.getByTestId("mzs-model-bind-11")).toBeTruthy();
  });

  it("blocks the model registry for an annotator", async () => {
    const { ModelRegistryPage } = await import("./Models/ModelRegistryPage");
    const { setMockScenario } = await import("../api");
    const { queryClient } = await renderPage(<ModelRegistryPage />);
    await screen.findByTestId("mzs-models-table");

    setMockScenario("annotator");
    queryClient.invalidateQueries({ queryKey: ["mzs"] });

    expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
  });

  it("lists deliveries with size, status and detail actions", async () => {
    const { DeliveryCenterPage } = await import("./Deliveries/DeliveryCenterPage");
    await renderPage(<DeliveryCenterPage />);

    expect(await screen.findByTestId("mzs-deliveries-table")).toBeTruthy();
    expect(screen.getByText("verify4-ASR_MANIFEST")).toBeTruthy();
    expect(screen.getByTestId("mzs-delivery-create")).toBeTruthy();
    expect(screen.getByTestId("mzs-delivery-detail-DL-032")).toBeTruthy();
    const filters = await screen.findByRole("group", { name: "搜索编号 / 名称 …" });
    const card = filters.closest('[class*="ant-card"]');
    expect(card).not.toBeNull();
    expect(card).toContainElement(screen.getByTestId("mzs-deliveries-table"));
  });

  it("blocks the delivery center for an annotator", async () => {
    const { DeliveryCenterPage } = await import("./Deliveries/DeliveryCenterPage");
    const { setMockScenario } = await import("../api");
    const { queryClient } = await renderPage(<DeliveryCenterPage />);
    await screen.findByTestId("mzs-deliveries-table");

    setMockScenario("annotator");
    queryClient.invalidateQueries({ queryKey: ["mzs"] });

    expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
  });

  it("renders the standalone task center filters in a card above the jobs", async () => {
    const { TaskCenterPage } = await import("./Tasks");
    await renderPage(<TaskCenterPage />);
    expect(await screen.findByTestId("mzs-task-center")).toBeTruthy();
    const filters = await screen.findByRole("group", { name: "状态" });
    const card = filters.closest('[class*="ant-card"]');
    expect(card).not.toBeNull();
    expect(card).toContainElement(filters);
  });

  it("shows the job list with the allowed actions only", async () => {
    const { TaskCenterPanel } = await import("../components/TaskCenter/TaskCenterPanel");
    await renderPage(<TaskCenterPanel />);

    expect(await screen.findByTestId("mzs-task-center")).toBeTruthy();
    expect(await screen.findByTestId("mzs-job-PL-013")).toBeTruthy();
    // PL-013 处于 paused：可继续、可取消，没有重试。
    expect(screen.getByTestId("mzs-job-resume-PL-013")).toBeTruthy();
    expect(screen.getByTestId("mzs-job-cancel-PL-013")).toBeTruthy();
    expect(screen.queryByTestId("mzs-job-retry-PL-013")).toBeNull();
    // PL-012 部分失败：可重试。
    expect(screen.getByTestId("mzs-job-retry-PL-012")).toBeTruthy();
    // 维护类任务默认不显示，只有显式筛选维护类才出现。
    expect(screen.queryByTestId("mzs-job-MT-031")).toBeNull();
  });
});
