ARG PI_VERSION

FROM debian:12.15-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS glibc
ARG PI_VERSION
ENV PATH=/pi/bin:$PATH
ADD --checksum=sha256:c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1 \
    https://nodejs.org/dist/v22.23.5/node-v22.23.5-linux-x64.tar.gz /tmp/node.tar.gz
RUN mkdir /pi && tar -xzf /tmp/node.tar.gz -C /pi --strip-components=1
RUN /pi/bin/npm install -g --prefix /pi --ignore-scripts @earendil-works/pi-coding-agent@${PI_VERSION}
RUN test "$(/pi/bin/pi --version)" = "${PI_VERSION}"

FROM alpine:3.21.10@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab AS musl
ARG PI_VERSION
ENV PATH=/pi/bin:$PATH
RUN apk add --no-cache libstdc++
ADD --checksum=sha256:5916fad10a05e47f2dcbd70f993a03967ffd51330f40415ec8afdd9928dc10be \
    https://unofficial-builds.nodejs.org/download/release/v22.23.5/node-v22.23.5-linux-x64-musl.tar.gz /tmp/node.tar.gz
RUN mkdir /pi && tar -xzf /tmp/node.tar.gz -C /pi --strip-components=1
RUN /pi/bin/npm install -g --prefix /pi --ignore-scripts @earendil-works/pi-coding-agent@${PI_VERSION}
RUN test "$(/pi/bin/pi --version)" = "${PI_VERSION}"
# Alpine 3.18 task images have a libstdc++ too old for Node 22; the launcher loads these instead.
RUN cp -L /usr/lib/libstdc++.so.6 /usr/lib/libgcc_s.so.1 /pi/lib/

FROM scratch
COPY --from=glibc /pi /glibc
COPY --from=musl /pi /musl
COPY --chmod=755 pi /pi
