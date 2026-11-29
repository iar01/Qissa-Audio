# PgBouncer: many client connections share a few Postgres connections (transaction pooling).
FROM alpine:3.20
RUN apk add --no-cache pgbouncer \
    && addgroup -S bouncer && adduser -S -G bouncer bouncer \
    && mkdir -p /etc/pgbouncer-run && chown bouncer:bouncer /etc/pgbouncer-run
COPY entrypoint.sh /entrypoint.sh
# Drop Windows line endings, in case git converted them on checkout.
RUN sed -i 's/\r$//' /entrypoint.sh && chmod 755 /entrypoint.sh
USER bouncer
EXPOSE 6432
HEALTHCHECK --interval=5s --timeout=3s --retries=10 CMD nc -z 127.0.0.1 6432 || exit 1
ENTRYPOINT ["/entrypoint.sh"]
