import { withAuth } from "next-auth/middleware";
import { NextResponse } from "next/server";

export default withAuth(
  function middleware(req) {
    const token = req.nextauth.token;
    const path = req.nextUrl.pathname;

    const isApproved = token?.is_approved === true || token?.role === "admin";

    // 1. Proteksi halaman admin hanya untuk akun dengan role admin
    if (path.startsWith("/admin")) {
      if (token?.role !== "admin") {
        return NextResponse.redirect(new URL("/", req.url));
      }
    }

    // 2. Proteksi rute VIP/Privat: Jika user belum disetujui admin, arahkan ke /pending
    const protectedRoutes = [
      "/signal",
      "/ownership",
      "/foreign",
      "/backtest",
      "/group",
      "/explorer",
    ];

    if (protectedRoutes.some((route) => path === route || path.startsWith(`${route}/`))) {
      if (!isApproved) {
        return NextResponse.redirect(new URL("/pending", req.url));
      }
    }

    // 3. Jika user yang sudah disetujui mencoba mengakses /pending, arahkan ke home
    if (path === "/pending" && isApproved) {
      return NextResponse.redirect(new URL("/", req.url));
    }
  },
  {
    callbacks: {
      authorized: ({ token, req }) => {
        const path = req.nextUrl.pathname;

        // Admin wajib login dan memiliki role admin
        if (path.startsWith("/admin")) {
          return !!token && token.role === "admin";
        }

        // Rute VIP yang wajib login (Guest otomatis diarahkan ke /login)
        const protectedRoutes = [
          "/signal",
          "/ownership",
          "/foreign",
          "/backtest",
          "/group",
          "/explorer",
        ];

        if (protectedRoutes.some((route) => path === route || path.startsWith(`${route}/`))) {
          return !!token;
        }

        // Rute publik (Home /, Detail Saham /[ticker], Login /login) bebas diakses guest
        return true;
      },
    },
    pages: {
      signIn: "/login",
    },
  }
);

export const config = {
  // Jalankan proxy middleware hanya pada rute yang diproteksi
  matcher: [
    "/admin/:path*",
    "/signal/:path*",
    "/ownership/:path*",
    "/foreign/:path*",
    "/backtest/:path*",
    "/group/:path*",
    "/explorer/:path*",
    "/pending",
  ],
};
