// 督办插件宿主侧：把督办接口代理到平台后端。
// 共享 API 通道在 handler 前要求登录会话；平台侧用实例的
// JUPYTERHUB_API_TOKEN 回查 hub 认实例属主——可见范围和建单
// 权限全部由平台判断，插件只搬字节。
export const name = 'dsh-web-supervision';

// 服务地址来自底座实例环境里的通用服务表（hub 按服务接入注册表
// 下发 DSH_SERVICE_URLS）；底座不提供任何场景专属 env。
function serviceUrl() {
    try {
        return (JSON.parse(process.env.DSH_SERVICE_URLS || '{}')
            .supervision) || 'http://supervision:8000'
    } catch {
        return 'http://supervision:8000'
    }
}
export const inject = ['connection', 'mcpManager'];

const ROUTES = [
    // [本地路径, 方法列表, 平台路径或（以 / 结尾时）查询 id 映射]
    // fetch 路由是精确匹配、同 path 只能注册一次，多方法并在一行
    ['/api/dsh-web-supervision/categories', ['GET'], '/api/supervision/categories'],
    ['/api/dsh-web-supervision/me', ['GET'], '/api/supervision/me'],
    ['/api/dsh-web-supervision/depts', ['GET'], '/api/supervision/depts'],
    // 部门名展示：/api/org 要平台会话才给——走实例令牌代理后
    // 普通用户不用单独 OAuth 也能看到部门名而不是数字 ID
    ['/api/dsh-web-supervision/org', ['GET'], '/api/org'],
    ['/api/dsh-web-supervision/tasks', ['GET', 'POST'], '/api/supervision/tasks'],
    // 平台侧详情是 /tasks/<id>；fetch 路由只能精确匹配，走 ?id=
    ['/api/dsh-web-supervision/task', ['GET'], '/api/supervision/tasks/'],
    ['/api/dsh-web-supervision/todos', ['GET'], '/api/supervision/todos'],
    ['/api/dsh-web-supervision/stats', ['GET'], '/api/supervision/stats'],
    ['/api/dsh-web-supervision/reports', ['GET'], '/api/supervision/reports'],
    ['/api/dsh-web-supervision/report', ['GET'], '/api/supervision/reports/'],
    // 审批动作也代理（?id=）：平台对实例身份一律 403，这条链路
    // 专供验证"实例内发起审批被拒"——智能体通道是只读的
    ['/api/dsh-web-supervision/step', ['POST'], '/api/supervision/steps/'],
    // S11 台账导入：智能体读规整结果（GET ?id=）、交回候选
    // 任务表（POST ?id= 是 candidates 端点）；上传/确认/作废
    // 不代理——写库动作平台只认 browser 会话
    ['/api/dsh-web-supervision/imports', ['GET'], '/api/supervision/imports'],
    ['/api/dsh-web-supervision/import', ['GET', 'POST'], '/api/supervision/imports/'],
    // 落实不代理：写操作平台只认 browser 会话，实例身份一律 403
];

async function proxy(request, platformPath) {
    const base = serviceUrl();
    const token = process.env.JUPYTERHUB_API_TOKEN || '';
    const url = new URL(request.url);
    let target = base + platformPath;
    if (platformPath.endsWith('/')) {
        target += url.searchParams.get('id') || '';
    } else {
        target += url.search;
    }
    try {
        const r = await fetch(target, {
            method: request.method,
            headers: {
                authorization: `token ${token}`,
                'content-type': 'application/json',
            },
            body:
                request.method === 'GET'
                    ? undefined
                    : await request.text(),
        });
        return new Response(await r.text(), {
            status: r.status,
            headers: { 'content-type': 'application/json' },
        });
    } catch (e) {
        return new Response(JSON.stringify({ error: String(e) }), {
            status: 502,
            headers: { 'content-type': 'application/json' },
        });
    }
}

export function apply(ctx) {
    // 督办智能体工具：supervision 服务的 MCP 通道
    const mcpBase = serviceUrl();
    ctx.mcpManager.register('supervision', {
        transport: 'streamable-http',
        url: `${mcpBase}/mcp`,
        headers: {
            authorization: `token ${process.env.JUPYTERHUB_API_TOKEN || ''}`,
        },
    });
    for (const [path, methods, target] of ROUTES) {
        ctx.effect(
            () =>
                ctx.connection.fetch.register({
                    path,
                    methods,
                    requestBody: 'buffered',
                    fetch: (request) => proxy(request, target),
                }),
            `${name}: ${methods.join('+')} ${path}`,
        );
    }
}
