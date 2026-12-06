FROM node:24-alpine AS web
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml ./
RUN corepack pnpm install --frozen-lockfile --ignore-scripts
COPY web/ ./
RUN corepack pnpm build

FROM golang:1.27.4-alpine AS build
ENV GOPROXY=https://goproxy.cn,direct
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
COPY --from=web /src/internal/api/static ./internal/api/static
ARG VERSION=0.6.4-node-steward
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -X main.version=$VERSION" -o /out/node-steward ./cmd/mihomo-smart-selector

FROM alpine:3.20
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
WORKDIR /app
COPY --from=build /out/node-steward /app/node-steward
USER 10001:10001
EXPOSE 8090
ENTRYPOINT ["/app/node-steward"]
