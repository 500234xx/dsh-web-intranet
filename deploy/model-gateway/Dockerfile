# 官方 LiteLLM Proxy 镜像：自带 prisma 引擎（虚拟密钥要落库）。
FROM ghcr.io/berriai/litellm:v1.109.1

# 模型网关：真实上游地址和密钥只进这个容器的环境，
# 用户实例拿到的是本网关签发的虚拟密钥。
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh
ENTRYPOINT ["/app/entrypoint.sh"]
