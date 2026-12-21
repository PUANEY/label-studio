import { observer } from "mobx-react";
import { types } from "mobx-state-tree";

import BaseTool from "./Base";
import ToolMixin from "../mixins/Tool";
import { useI18n } from "../i18n";
import { Tool } from "../components/Toolbar/Tool";
import { ArrowClockwiseIcon, ArrowCounterClockwiseIcon } from "@humansignal/icons";

const ToolView = observer(({ item }) => {
  const { t } = useI18n();

  return (
    <>
      <Tool
        active={item.selected}
        icon={<ArrowCounterClockwiseIcon />}
        ariaLabel="rotate-left"
        label={t("editor.tools.rotate_left")}
        shortcut="tool:rotate-left"
        onClick={() => {
          item.rotate(-90);
        }}
      />
      <Tool
        active={item.selected}
        icon={<ArrowClockwiseIcon />}
        ariaLabel="rotate-right"
        label={t("editor.tools.rotate_right")}
        shortcut="tool:rotate-right"
        onClick={() => {
          item.rotate(90);
        }}
      />
    </>
  );
});

const _Tool = types
  .model("RotateTool", {
    group: "control",
  })
  .views((self) => ({
    get viewClass() {
      return () => <ToolView item={self} />;
    },
  }))
  .actions((self) => ({
    rotate(degree) {
      self.obj.rotate(degree);
    },
  }));

const Rotate = types.compose(_Tool.name, ToolMixin, BaseTool, _Tool);

export { Rotate };
