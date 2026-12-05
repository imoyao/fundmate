---
title: 使用 Docker 安装环境
---
## MySQL

- 拉取镜像

```bash
docker pull mysql:8.0.27
```

- 运行服务

```bash
docker run --name mysql8027 -e MYSQL_ROOT_PASSWORD=123456 -d -p 3307:3306 mysql:8.0.27
# 另一个更加丰富的命令（TODO:文件目录映射好像有问题，至少WSL2上会报错）
docker run -p 3306:3306 --restart=always --name mysql8027 \
  -v /opt/docker_v/mysql/conf:/etc/mysql/conf.d \
  -v /data/mysql/my.cnf:/etc/mysql/my.cnf \
  -v /data/mysql/data:/var/lib/mysql \
  -e MYSQL_ROOT_PASSWORD=123456 -d imageID
```

::: tip
-p 3306:3306：将主机的 3307 端口映射到容器的 3306 端口
-v /opt/docker_v/mysql/conf:/etc/mysql/conf.d：将主机/opt/docker_v/mysql/conf 目录挂载到容器的/etc/mysql/conf.d
-e MYSQL_ROOT_PASSWORD=123456：初始化 root 用户的密码
-d: 后台运行容器，并返回容器 ID
imageID: 指定所使用的上一步拉取的 mysql 镜像 ID
:::

- 进入容器

```bash
docker exec -it mysql8027 bash
```

- 停止容器

```shell
docker stop {{CONTAINER_ID}}
```

## 相关链接

- [Docker 安装 MySQL | 菜鸟教程](https://www.runoob.com/docker/docker-install-mysql.html)
- [Docker 安装 Mysql 5.7 - 叨叨软件测试 - 博客园](https://www.cnblogs.com/daodaotest/p/13172272.html)
- [Docker 创建运行多个 mysql 容器 - 小何同學 - 博客园](https://www.cnblogs.com/heyangyi/p/9288402.html)

## 应用部署

生产环境建议以 `Docker` + `Gunicorn` + `supervisor` + `Nginx` 的组合部署应用。

实操参考：[nginx+uwsgi 和 nginx+gunicorn 区别、如何部署 - 简书](https://www.jianshu.com/p/be2b587a900e)

- [Deploy Flask Applications with uWSGI and Nginx](https://hackersandslackers.com/deploy-flask-uwsgi-nginx/)
- [Gunicorn 与 uWSGI 之我见 · 跬步](https://zhu327.github.io/2018/08/29/gunicorn%E4%B8%8Euwsgi%E4%B9%8B%E6%88%91%E8%A7%81/)

### Nginx 反代：SSE 端点必须单独配

账本精灵的块级流式端点 `POST /api/agent/chat/stream/`（`text/event-stream`）**对反代有硬约束**：Nginx 默认 `proxy_buffering on` 会把事件攒成一批下发，流式退化成「等全部写完才一次性出现」。该 location 需单独配：

```nginx
location /api/agent/chat/stream/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_buffering off;      # 关缓冲，否则 SSE 退化
    proxy_read_timeout 300s;  # 须大于心跳间隔 15s
    gzip off;
    proxy_set_header Connection "";
}
```

完整说明（含 gunicorn `--timeout` 的边界与部署后验收步骤）见 `docs/ops/deployment.md` §1.1.1。
