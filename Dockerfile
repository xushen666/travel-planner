# ===== 智旅通 TravelMate 后端镜像（ticket 06；review 修复轮）=====
# 基础镜像：python:3.12-slim（与本地 venv 一致，Python 3.12）
# 运行入口：uvicorn app.main:app（工作目录 /backend；--host/--port 经
# HOST/PORT 环境变量覆盖，默认 0.0.0.0:8000，见末尾 CMD）
#
# 设计要点：
# 1. 分层缓存：先 COPY requirements.txt 装依赖，再 COPY 代码，改代码不重装依赖；
# 2. 容器内路径与 config.py 的 PROJECT_ROOT 推导一致（/backend/app/config.py
#    -> parents[2] = /），即知识库=/data/knowledge、提示词=/data/prompts、
#    向量库=/backend/data/vectorstore（compose 用命名卷持久化 /backend/data，
#    同时覆盖向量库与 MD5 清单 knowledge_md5.txt，review P0-1）；
# 3. 非 root 运行（travelmate 用户，uid=1000）；.env 不入镜像，
#    密钥只经 compose env_file 在运行时注入；
# 4. 不 COPY frontend/：本镜像面向 API 服务，前端可用 compose 挂载
#    frontend/ 目录或本地静态服务访问（见 README「Docker 部署」小节）。

FROM python:3.12-slim

# 环境：非交互安装、UTF-8、日志实时输出、不写 .pyc
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

WORKDIR /backend

# 先装依赖（利用构建缓存：requirements.txt 不变则跳过 pip install）
# 国内网络：默认走清华 PyPI 镜像（直连稳定，绕开代理抖动——真机构建时发现
# 代理对个别包元数据请求偶发返回空响应，导致 pip "from versions: none"）；
# 海外环境可加 --build-arg PIP_INDEX_URL=https://pypi.org/simple 切回官方源
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt -i ${PIP_INDEX_URL}

# 复制后端代码（backend/data 运行产物已由 .dockerignore 排除）
COPY backend/ ./

# 复制知识库与提示词（compose 绑定挂载同名目录后由宿主文件热更新覆盖）
COPY data/ /data/

# 非 root 运行用户：预建向量库/日志目录并授权（compose 命名卷继承所有权）
RUN useradd -m -u 1000 travelmate \
    && mkdir -p /backend/data/vectorstore /backend/logs \
    && chown -R travelmate:travelmate /backend /data
USER travelmate

# 运行态数据挂载点（compose 定义 travelmate_data 命名卷，挂 /backend/data：
# 覆盖向量库与 MD5 清单，review P0-1）
VOLUME /backend/data

EXPOSE 8000

# 启动命令（工作目录 /backend，uvicorn 直接引用 app.main:app）；
# HOST/PORT 可经环境变量覆盖（compose environment 已注入，默认 0.0.0.0:8000，
# 与 ports 映射一致；review P1-5：修复原先 CMD 不读取环境变量的无效配置）
CMD ["sh", "-c", "uvicorn app.main:app --host ${HOST:-0.0.0.0} --port ${PORT:-8000}"]
