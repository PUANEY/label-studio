/**
 * 稳定错误码字典与状态码映射（方案 D）。
 *
 * - 错误码来自 docs/maizhishu/contracts/jobs-and-errors.md；前端按 code 翻译。
 * - 原生旧接口没有稳定 code 时，只按 HTTP 状态映射，不做服务端 message 的正则翻译；
 *   技术细节（message、request_id、URL）保持原值。
 */

import { hasString, registerStrings, t } from "./index";

const ERROR_STRINGS = {
  "error.INVALID_PARAMETER": { "zh-CN": "请求参数不正确", "en-US": "Invalid request parameters" },
  "error.AUTHENTICATION_REQUIRED": { "zh-CN": "登录状态已失效", "en-US": "Session expired" },
  "error.PERMISSION_DENIED": { "zh-CN": "没有执行该操作的权限", "en-US": "You are not allowed to perform this action" },
  "error.NOT_FOUND": {
    "zh-CN": "对象不存在、不可见或产物不可用",
    "en-US": "The object does not exist, is not visible, or the artifact is unavailable",
  },
  "error.VERSION_CONFLICT": {
    "zh-CN": "数据已被他人修改，请刷新后重试",
    "en-US": "Someone else changed this data. Refresh and retry.",
  },
  "error.IDEMPOTENCY_CONFLICT": {
    "zh-CN": "重复提交的内容与首次不一致，请使用新的幂等键",
    "en-US": "The repeated request differs from the first one; use a new idempotency key",
  },
  "error.INVALID_JOB_STATE": {
    "zh-CN": "任务状态已变化，请刷新后重试",
    "en-US": "The job state changed. Refresh and retry.",
  },
  "error.MODEL_REVISION_CHANGED": {
    "zh-CN": "模型端点版本已变化，请重新做兼容检查",
    "en-US": "The model endpoint revision changed; run the compatibility check again",
  },
  "error.MODEL_BOUND": {
    "zh-CN": "模型已绑定项目，请先解绑（可先禁用）",
    "en-US": "The model is bound to a project; unbind it first",
  },
  "error.MODEL_UNAVAILABLE": {
    "zh-CN": "模型不可用，请检查健康状态、启用状态与配置版本",
    "en-US": "The model is unavailable; check health, enabled state and config revision",
  },
  "error.PRELABEL_UNAVAILABLE": {
    "zh-CN": "请先为项目绑定兼容模型",
    "en-US": "Bind a compatible model to the project first",
  },
  "error.PRELABEL_DISABLED": {
    "zh-CN": "预标注已停用，不再接受新的运行",
    "en-US": "Prelabeling is disabled and accepts no new runs",
  },
  "error.POLICY_VERSION_CHANGED": {
    "zh-CN": "预标注策略已变化，请重新预览",
    "en-US": "The prelabeling policy changed; preview again",
  },
  "error.MAINTENANCE_LOCKED": {
    "zh-CN": "项目正在维护，请等待维护完成",
    "en-US": "The project is under maintenance; wait for it to finish",
  },
  "error.PURGE_CONFIRMATION_INVALID": {
    "zh-CN": "清理确认已失效，请重新预览并核对项目名",
    "en-US": "The purge confirmation expired; preview again and confirm the project name",
  },
  "error.PURGE_CONFIRMATION_REQUIRED": {
    "zh-CN": "整项目清理必须走预览与确认流程",
    "en-US": "Whole-project cleanup must go through preview and confirmation",
  },
  "error.ACCESS_REVOKED": { "zh-CN": "执行权限已被撤销", "en-US": "Permission to run the job was revoked" },
  "error.CONVERSION_FAILED": { "zh-CN": "导出转换失败", "en-US": "Export conversion failed" },
  "error.ENDPOINT_NOT_ALLOWED": {
    "zh-CN": "推理服务地址未获准",
    "en-US": "Inference service address is not approved",
  },
  "error.HANDLER_UNAVAILABLE": {
    "zh-CN": "任务处理程序不可用",
    "en-US": "The job handler is unavailable",
  },
  "error.INCOMPLETE_JOB": { "zh-CN": "任务未处理完所有项目", "en-US": "The job did not process all items" },
  "error.INPUT_REVISION_CHANGED": {
    "zh-CN": "输入已变化，请重新确认",
    "en-US": "The input changed. Confirm it again.",
  },
  "error.INVALID_MODEL_OUTPUT": { "zh-CN": "模型返回的结果无效", "en-US": "The model returned an invalid result" },
  "error.INVALID_PRELABEL_SNAPSHOT": {
    "zh-CN": "预标注任务快照无效",
    "en-US": "The prelabeling job snapshot is invalid",
  },
  "error.INVALID_PURGE_SNAPSHOT": { "zh-CN": "清理任务快照无效", "en-US": "The purge job snapshot is invalid" },
  "error.JOB_EXECUTION_FAILED": { "zh-CN": "任务执行失败", "en-US": "Job execution failed" },
  "error.MAINTENANCE_LATCH_LOST": {
    "zh-CN": "此任务已不再持有项目维护锁，请重新发起清理",
    "en-US": "This job no longer holds the project maintenance lock. Start a new purge.",
  },
  "error.PAYLOAD_TOO_LARGE": { "zh-CN": "推理请求过大", "en-US": "The inference request is too large" },
  "error.PURGE_DISABLED": { "zh-CN": "项目清理已停用", "en-US": "Project cleanup is disabled" },
  "error.UNSUPPORTED_ADAPTER": { "zh-CN": "不支持此模型适配器", "en-US": "This model adapter is unsupported" },
  "error.UPSTREAM_REJECTED": { "zh-CN": "推理服务拒绝了请求", "en-US": "The inference service rejected the request" },
  "error.UPSTREAM_TEMPORARY": {
    "zh-CN": "上游服务暂时不可用",
    "en-US": "The upstream service is temporarily unavailable",
  },
  "error.SNAPSHOT_EXPIRED": {
    "zh-CN": "交付快照已过期，请新建交付",
    "en-US": "The delivery snapshot expired; create a new delivery",
  },
  "error.SOURCE_CHANGED": {
    "zh-CN": "素材源已变化，请核查后新建交付",
    "en-US": "The source changed; verify it and create a new delivery",
  },
  "error.LAST_ADMIN_REQUIRED": {
    "zh-CN": "必须保留至少一个有效组织管理员",
    "en-US": "At least one active organization administrator must remain",
  },
  "error.SYSTEM_ROLE_PROTECTED": {
    "zh-CN": "内置角色受保护，不能删除或停用",
    "en-US": "Built-in roles cannot be deleted or disabled",
  },
  "error.ROLE_HAS_MEMBERS": {
    "zh-CN": "该角色仍有关联用户，请先移除或转派后再删除",
    "en-US": "This role still has assigned members; remove or reassign them first",
  },
  "error.SYSTEM_MENU_PROTECTED": {
    "zh-CN": "内置菜单受保护，不能删除或停用",
    "en-US": "Built-in menus cannot be deleted or disabled",
  },
  "error.PROJECT_NAME_MISMATCH": {
    "zh-CN": "项目名称不一致，请刷新后重新输入",
    "en-US": "The project name does not match. Refresh and type it again.",
  },
  "error.MENU_NOT_EMPTY": {
    "zh-CN": "该菜单下仍有子项，请先移动或移除",
    "en-US": "This menu still has children; move or remove them first",
  },
  "error.INCOMPATIBLE_CONFIG": {
    "zh-CN": "配置与模型能力不兼容",
    "en-US": "The configuration is not compatible with the model capabilities",
  },
  "error.UNSUPPORTED_FORMAT": {
    "zh-CN": "不支持的导出格式或媒体选项",
    "en-US": "Unsupported export format or media option",
  },
  "error.INELIGIBLE_TASKS": { "zh-CN": "所选任务不可交付", "en-US": "The selected tasks are not deliverable" },
  "error.RATE_LIMITED": { "zh-CN": "操作过于频繁，请稍后再试", "en-US": "Too many requests, try again later" },
  "error.PERSISTENCE_UNAVAILABLE": {
    "zh-CN": "服务暂时无法保存，请稍后重试",
    "en-US": "The service could not persist this right now, try again later",
  },
} as const;

registerStrings(ERROR_STRINGS);

/** 旧接口没有稳定 code 时的显式状态映射（不做 message 匹配）。 */
export const statusToErrorCode = (status: number | undefined | null): string | null => {
  if (!status) return null;
  if (status === 400 || status === 422) return "INVALID_PARAMETER";
  if (status === 401) return "AUTHENTICATION_REQUIRED";
  if (status === 403) return "PERMISSION_DENIED";
  if (status === 404) return "NOT_FOUND";
  if (status === 409) return "VERSION_CONFLICT";
  if (status === 429) return "RATE_LIMITED";
  if (status >= 500) return "PERSISTENCE_UNAVAILABLE";
  return null;
};

/** 稳定 code → 本地化文案；未知 code 回落到调用方给的技术信息。 */
export const translateErrorCode = (code: string | null | undefined, fallback: string): string => {
  if (!code) return fallback;
  const key = `error.${code}`;
  return hasString(key) ? t(key) : fallback;
};
