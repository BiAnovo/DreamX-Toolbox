export interface ErrorCodeEntry {
  code: string
  module: '试听' | '导入' | '命名 / 导出' | '系统'
  title: string
  detail: string
  action: string
}

export const errorCodeCatalog: ErrorCodeEntry[] = [
  {
    code: 'PLAY_SOURCE_MISSING',
    module: '试听',
    title: '缺少可试听源',
    detail: '当前素材没有页面内文件对象，也没有本地文件路径。',
    action: '重新导入素材，或确认素材仍在待处理 / 已处理列表中。',
  },
  {
    code: 'PLAY_BROWSER_AUDIO_UNAVAILABLE',
    module: '试听',
    title: '浏览器音频能力不可用',
    detail: '当前运行环境无法创建 HTML Audio 播放器。',
    action: '换用 Chrome / Edge，或刷新页面后重试。',
  },
  {
    code: 'PLAY_RUNTIME_UNAVAILABLE',
    module: '试听',
    title: '试听服务未连接',
    detail: '界面无法连接桌面运行时或本地试听服务。',
    action: '桌面版请重新打开应用；开发模式请确认已运行 npm run service，且端口没有被拦截。',
  },
  {
    code: 'PLAY_FILE_NOT_FOUND',
    module: '试听',
    title: '文件不可读或不存在',
    detail: '本地服务无法读取请求的音频文件。',
    action: '确认文件没有被移动、删除、占用，或重新导入素材。',
  },
  {
    code: 'PLAY_FORMAT_UNSUPPORTED',
    module: '试听',
    title: '格式未列入试听支持',
    detail: '文件扩展名不在当前试听白名单内。',
    action: '转换为 wav / mp3 / ogg / flac / aif / aiff / m4a / aac 后重试。',
  },
  {
    code: 'PLAY_BROWSER_UNSUPPORTED_SOURCE',
    module: '试听',
    title: '浏览器无法解码音频源',
    detail: '文件可读，但浏览器无法直接播放该编码或封装。',
    action: '系统会自动尝试转 WAV；如仍失败，请查看转码错误代码。',
  },
  {
    code: 'PLAY_TRANSCODE_UNAVAILABLE',
    module: '试听',
    title: '转码工具不可用',
    detail: '本地服务无法启动 FFmpeg。',
    action: '确认 ffmpeg 已安装并可在命令行直接运行。',
  },
  {
    code: 'PLAY_TRANSCODE_FAILED',
    module: '试听',
    title: '音频转码失败',
    detail: 'FFmpeg 已启动，但无法把当前音频转换为 WAV 试听流。',
    action: '检查源文件是否损坏，或先用外部工具转换格式。',
  },
  {
    code: 'IMPORT_HASH_FAILED',
    module: '导入',
    title: '指纹计算失败',
    detail: '浏览器无法计算部分文件的 SHA-256 指纹。',
    action: '文件仍会导入，但重复素材判断可能不完整。',
  },
  {
    code: 'EXECUTE_CONFLICT_BLOCKED',
    module: '命名 / 导出',
    title: '重名冲突阻止导出',
    detail: '右侧结果池存在多个相同目标路径。',
    action: '调整命名规则或描述，让所有目标文件名唯一。',
  },
  {
    code: 'EXECUTE_PICKER_CANCELLED',
    module: '命名 / 导出',
    title: '已取消目录选择',
    detail: '用户关闭或取消了输出目录选择器。',
    action: '重新点击导出并选择输出目录。',
  },
  {
    code: 'EXECUTE_WRITE_FAILED',
    module: '命名 / 导出',
    title: '文件写入失败',
    detail: '浏览器无法把源文件写入目标目录。',
    action: '检查目标目录权限和剩余空间，然后重试。',
  },
  {
    code: 'SYSTEM_RUNTIME_UNAVAILABLE',
    module: '系统',
    title: '本地服务不可用',
    detail: '初始化自检无法连接桌面运行时或本地服务。',
    action: '桌面版请重新打开应用；开发模式请启动 npm run service 后重新执行自检。',
  },
]

export const errorCodeModules = ['试听', '导入', '命名 / 导出', '系统'] as const

export function getErrorCodeEntry(code: string) {
  return errorCodeCatalog.find((entry) => entry.code === code) ?? null
}
