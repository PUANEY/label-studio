export const messageStrings = {
  "editor.messages.DONE": { "zh-CN": "已完成！", "en-US": "Done!" },
  "editor.messages.NO_COMP_LEFT": { "zh-CN": "没有更多标注", "en-US": "No more annotations" },
  "editor.messages.NO_NEXT_TASK": { "zh-CN": "任务已全部完成！", "en-US": "You're all caught up!" },
  "editor.messages.NO_ACCESS": { "zh-CN": "你无权访问此任务", "en-US": "You don't have access to this task" },
  "editor.messages.CONFIRM_TO_DELETE_ALL_REGIONS": {
    "zh-CN": "确定要删除所有已标注区域吗？",
    "en-US": "Please confirm you want to delete all labeled regions",
  },
  "editor.messages.submitted": { "zh-CN": "标注已提交。", "en-US": "Your annotation has been submitted." },
  "editor.messages.viewed_all": {
    "zh-CN": "你已查看此任务的所有标注。",
    "en-US": "You've viewed all annotations for this task.",
  },
  "editor.messages.queue_complete": {
    "zh-CN": "队列中的所有任务均已完成。",
    "en-US": "All tasks in the queue have been completed",
  },
  "editor.messages.previous": { "zh-CN": "上一条任务", "en-US": "Previous task" },
  "editor.messages.go_previous": { "zh-CN": "返回上一条任务", "en-US": "Go to Previous Task" },
  "editor.messages.loading": { "zh-CN": "正在加载任务", "en-US": "Loading task" },
  "editor.messages.review_instructions": { "zh-CN": "审核说明", "en-US": "Review Instructions" },
  "editor.messages.labeling_instructions": { "zh-CN": "标注说明", "en-US": "Labeling Instructions" },
  "editor.messages.required": {
    "zh-CN": "<b>{modelName}</b> 必须设置 <b>{field}</b> 属性",
    "en-US": "Attribute <b>{field}</b> is required for <b>{modelName}</b>",
  },
  "editor.messages.unknown_tag": {
    "zh-CN": "<b>{modelName}#{field}</b> 引用的标签 <b>{value}</b> 未注册。",
    "en-US": "Tag with name <b>{value}</b> is not registered. Referenced by <b>{modelName}#{field}</b>.",
  },
  "editor.messages.missing_tag": {
    "zh-CN": "配置中不存在 <b>{modelName}#{field}</b> 引用的标签 <b>{value}</b>。",
    "en-US": "Tag with name <b>{value}</b> does not exist in the config. Referenced by <b>{modelName}#{field}</b>.",
  },
  "editor.messages.unsupported_tag": {
    "zh-CN": "<b>{modelName}</b> 的属性 <b>{field}</b> 无效：引用了 <b>{value}</b>，但仅支持 <b>{validType}</b>。",
    "en-US":
      "Invalid attribute <b>{field}</b> for <b>{modelName}</b>: referenced tag is <b>{value}</b>, but <b>{modelName}</b> can only control <b>{validType}</b>",
  },
  "editor.messages.parent_tag": {
    "zh-CN": "标签 <b>{value}</b> 必须是以下标签之一的子标签：<b>{validType}</b>。",
    "en-US": "Tag <b>{value}</b> must be a child of one of the tags <b>{validType}</b>.",
  },
  "editor.messages.bad_type": {
    "zh-CN": "标签 <b>{modelName}</b> 的属性 <b>{field}</b> 类型无效。有效类型：<b>{validType}</b>。",
    "en-US":
      "Attribute <b>{field}</b> of tag <b>{modelName}</b> has invalid type. Valid types are: <b>{validType}</b>.",
  },
  "editor.messages.internal": {
    "zh-CN": "内部错误。请查看浏览器控制台了解详情，重试或联系开发人员。<br/>{value}",
    "en-US": "Internal error. See browser console for more info. Try again or contact developers.<br/>{value}",
  },
  "editor.messages.audio": {
    "zh-CN": "音频加载失败。请检查任务中的 {attr} 字段。",
    "en-US": "Error while loading audio. Check {attr} field in task.",
  },
  "editor.messages.technical": { "zh-CN": "技术详情：", "en-US": "Technical description: " },
  "editor.messages.url_error": {
    "zh-CN": "无法加载 <code>{attr}</code> 指定的 URL。",
    "en-US": "There was an issue loading URL from <code>{attr}</code> value.",
  },
  "editor.messages.s3": {
    "zh-CN": "请求参数无效。如果使用 S3，请检查存储桶的区域名称。",
    "en-US":
      "The request parameters are invalid. If you are using S3, make sure you’ve specified the right bucket region name.",
  },
  "editor.messages.cors": {
    "zh-CN": "静态服务器可能允许所有跨域请求。",
    "en-US": "Most likely that's because static server has wide-open CORS.",
  },
  "editor.messages.check": { "zh-CN": "请检查以下项目：", "en-US": "Things to look out for:" },
  "editor.messages.valid_url": { "zh-CN": "URL 是否有效", "en-US": "URL is valid" },
  "editor.messages.network": { "zh-CN": "网络是否可用", "en-US": "Network is reachable" },
  "editor.messages.scheme": {
    "zh-CN": "URL 协议是否与服务一致，例如两者均为 HTTPS",
    "en-US": "URL scheme matches the service scheme, i.e. https and https",
  },
  "editor.messages.check_cors": {
    "zh-CN": "静态服务器是否允许所有跨域请求",
    "en-US": "The static server has wide-open CORS",
  },
};
