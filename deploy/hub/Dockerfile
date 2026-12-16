FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs npm curl \
    && rm -rf /var/lib/apt/lists/*

# configurable-http-proxy 是 JupyterHub 自带的反向代理
RUN npm install -g configurable-http-proxy@5.4.0

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# 配置放 /etc/dsh-web，不能被 hub-data 卷（/srv/jupyterhub）盖住
COPY jupyterhub_config.py intranet_auth.py isc_auth.py isc_cas.py sm_crypto.py rsa_isc.py pause_state.py guardian.py /etc/dsh-web/
COPY templates/ /etc/dsh-web/templates/
RUN mkdir -p /srv/jupyterhub/logs

WORKDIR /srv/jupyterhub
EXPOSE 8000
CMD ["jupyterhub", "-f", "/etc/dsh-web/jupyterhub_config.py"]
