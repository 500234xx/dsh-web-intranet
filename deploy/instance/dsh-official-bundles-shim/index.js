// 上游 @deepseek-ai/dsh-official-bundles 的影子包：
// 放在 dsh-plugin-manager/node_modules/@deepseek-ai/ 下，按 node
// 就近解析规则只遮 plugin-manager 的这一个 import——其余消费方
// （dsh-app-boot 的 PROFILE_TEMPLATES 等）仍走上游原包。
//
// 与上游导出面的唯一差别——「已不在安装树里的官方可选包」除名：
//
//   OFFICIAL_ON_DEMAND_CATALOG = []
//     上游按需目录（subagent-claude-code/codex）指向 GitHub 安装
//     通道，内网走不通；置空后 listBundles 不再枚举 missing 死卡。
//   OPTIONAL_BUNDLES = 上游名单 ∩ 安装树里目录仍存在的包
//     镜像构建时删掉目录的可选 bundle 不再标记 optional——上游
//     readBundles 对「shipped 但目录缺失」的 optional 包会产出
//     error 行（插件页 "Problem / Not installed" 死卡）；除名后
//     静默跳过。目录仍在的（含系统件与经市场装进 profile 的）
//     不受影响。市场安装的可选件以普通已装插件呈现，合理。
//
// 上游新增导出时这里的具名 import 会直接报错——响亮失败，
// 不会静默错配，镜像重建时照升级指南补齐名单即可。
import { existsSync } from "node:fs";
import { join } from "node:path";

import {
    CONNECTOR_BUNDLES,
    DEFAULT_PROFILE_BUNDLES,
    DESKTOP_ONLY_BUNDLES,
    EXPERIMENTAL_BUNDLES,
    EXTENSION_BUNDLES,
    HIDDEN_BUNDLES,
    INSTALLATION_OWNED_PROFILE_TUPLES,
    MORE_BUNDLES,
    ON_DEMAND_BUNDLES,
    OPTIONAL_BUNDLES as UPSTREAM_OPTIONAL_BUNDLES,
    PROFILE_TEMPLATES,
    PROTECTED_PLUGINS,
    RETIRED_BUNDLES,
} from "file:///usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/dsh-official-bundles/lib/index.js";

export {
    CONNECTOR_BUNDLES,
    DEFAULT_PROFILE_BUNDLES,
    DESKTOP_ONLY_BUNDLES,
    EXPERIMENTAL_BUNDLES,
    EXTENSION_BUNDLES,
    HIDDEN_BUNDLES,
    INSTALLATION_OWNED_PROFILE_TUPLES,
    MORE_BUNDLES,
    ON_DEMAND_BUNDLES,
    PROFILE_TEMPLATES,
    PROTECTED_PLUGINS,
    RETIRED_BUNDLES,
};

export const OFFICIAL_ON_DEMAND_CATALOG = [];
export const OFFICIAL_CONNECTOR_CATALOG = [];

// @deepseek-ai 安装树 scope 目录（上游 dsh 全局安装的 node_modules）。
const SCOPE_DIR = "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai";

export const OPTIONAL_BUNDLES = UPSTREAM_OPTIONAL_BUNDLES.filter((name) =>
    !name.startsWith("@deepseek-ai/") ||
    existsSync(join(SCOPE_DIR, name.slice("@deepseek-ai/".length))),
);
