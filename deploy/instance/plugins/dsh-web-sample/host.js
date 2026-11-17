// 示例插件宿主侧：注册一条需要登录的后端路由。
// connection.fetch 路由挂在共享 API 通道上，未认证的请求在到达 handler
// 之前就被拒（401），只有已登录用户的会话能进来。
export const name = 'dsh-web-sample';
export const inject = ['connection'];

export function apply(ctx) {
    ctx.effect(
        () =>
            ctx.connection.fetch.register({
                path: '/api/dsh-web-sample/ping',
                methods: ['GET'],
                requestBody: 'buffered',
                fetch: async () =>
                    new Response(
                        JSON.stringify({
                            ok: true,
                            plugin: name,
                            at: new Date().toISOString(),
                        }),
                        { headers: { 'content-type': 'application/json' } },
                    ),
            }),
        'dsh-web-sample: /api/dsh-web-sample/ping',
    );
}
