/**
 * Mock 场景切换（仅 mock 模式渲染）。
 * 用于验收时走通空态 / 存储未知 / 接口失败 / 无权限 / 未分配角色等路径。
 */

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Button, Select } from "@humansignal/ui";
import { getMockScenario, resetMock, setMockScenario } from "../api";
import { MOCK_SCENARIOS, type MockScenario } from "../api/mock/store";
import { useI18n, type I18nKey } from "../i18n";

export const MockPanel = () => {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const [scenario, setScenario] = useState<MockScenario>(getMockScenario());

  const options = MOCK_SCENARIOS.map((value) => ({ value, label: t(`shell.scenario.${value}` as I18nKey) }));

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["mzs"] });
  };

  return (
    <div
      className="flex flex-col gap-tightest rounded-small border border-neutral-border-subtle p-tight"
      data-testid="mzs-mock-panel"
    >
      <div className="flex items-center justify-between gap-tight">
        <span className="text-xs font-medium text-neutral-content-subtle">{t("shell.mockBadge")}</span>
      </div>
      <Select
        size="small"
        options={options}
        value={scenario}
        onChange={(value: MockScenario) => {
          setMockScenario(value);
          setScenario(value);
          refresh();
        }}
        dataTestid="mzs-mock-scenario"
        aria-label={t("shell.mockScenario")}
      />
      <p className="text-xs text-neutral-content-subtler">{t("shell.mockHint")}</p>
      <Button
        size="small"
        look="outlined"
        variant="neutral"
        onClick={() => {
          resetMock();
          setScenario(getMockScenario());
          refresh();
        }}
        data-testid="mzs-mock-reset"
      >
        {t("shell.mockReset")}
      </Button>
    </div>
  );
};
