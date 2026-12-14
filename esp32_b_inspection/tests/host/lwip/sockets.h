#pragma once
#include <winsock2.h>
#include <ws2tcpip.h>
#include <cerrno>
inline int fcntl(int fd, int, int) {
  u_long one = 1;
  return ioctlsocket(fd, FIONBIO, &one);
}
#define F_SETFL 1
#define O_NONBLOCK 1
#define close closesocket
inline int hostError() { return WSAGetLastError() == WSAEWOULDBLOCK ? EAGAIN : EIO; }
#undef errno
#define errno hostError()
inline int hostRecv(int fd, void *p, int n, int flags) { return recv(fd, (char *)p, n, flags); }
inline int hostSend(int fd, const void *p, int n, int flags) {
  return send(fd, (const char *)p, n, flags);
}
inline int hostRecvFrom(int fd, void *p, int n, int flags, sockaddr *a, int *s) {
  return recvfrom(fd, (char *)p, n, flags, a, s);
}
inline int hostSendTo(int fd, const void *p, int n, int flags, sockaddr *a, int s) {
  return sendto(fd, (const char *)p, n, flags, a, s);
}
inline int hostOpt(int fd, int l, int opt, const void *p, int n) {
  return setsockopt(fd, l, opt, (const char *)p, n);
}
#define recv hostRecv
#define send hostSend
#define recvfrom hostRecvFrom
#define sendto hostSendTo
#define setsockopt hostOpt
