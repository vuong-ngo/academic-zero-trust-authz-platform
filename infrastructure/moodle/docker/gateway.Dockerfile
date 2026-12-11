# syntax=docker/dockerfile:1
FROM nginx:1.28-alpine
COPY config/nginx/nginx.conf /etc/nginx/nginx.conf
USER 101:101
ENTRYPOINT ["nginx", "-g", "daemon off;"]
CMD []
