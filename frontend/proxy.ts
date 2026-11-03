import { withAuth } from "next-auth/middleware";
import { NextResponse } from "next/server";

// Cache in-memory singkat untuk efisiensi performa middleware
let cachedGateSetting: { value: boolean; timestamp: number } | null = null;
const CACHE_TTL_MS = 5000; // 5 detik

async function getAuthGateSetting(): Promise<boolean> {
  const now = Date.now();
  if (cachedGateSetting && now - cachedGateSetting.timestamp < CACHE_TTL_MS) {
    return cachedGateSetting.value;
  }

  try {
    const apiUrl = process.env.INTERNAL_BACKEND_URL || "http://127.0.0.1:8001";
    const res = await fetch(`${apiUrl}/api/users/settings/auth-gate`, {
      cache: "no-store",
      headers: { "Cache-Control": "no-cache", Pragma: "no-cache" },
      signal: AbortSignal.timeout(1500),
    });

    if (res.ok) {
      const data = await res.json();
      const isEnabled = data?.require_login_full_feature ?? true;
      cachedGateSetting = { value: isEnabled, timestamp: now };
      return isEnabled;
    }
  } catch (e) {
    console.error("Gagal memeriksa status auth-gate:", e);
  }

  return cachedGateSetting ? cachedGateSetting.value : true;
}

export default withAuth(
  async function middleware(req) {
    const token = req.nextauth.token;
    const path = req.nextUrl.pathname;

    const isApproved = token?.is_approved === true || token?.role === "admin";

    // 1. Proteksi halaman admin hanya untuk akun dengan role admin
    if (path.startsWith("/admin")) {
      if (token?.role !== "admin") {
        return NextResponse.redirect(new URL("/", req.url));
      }
    }

    const isGateActive = await getAuthGateSetting();

    // 2. Proteksi rute VIP/Privat: Jika opsi login akses full fitur aktif & user belum disetujui, arahkan ke /pending
    const protectedRoutes = [
      "/signal",
      "/foreign",
      "/backtest",
      "/ownership",
      "/group",
      "/explorer",
    ];

    if (isGateActive && protectedRoutes.some((route) => path === route || path.startsWith(`${route}/`))) {
      if (!isApproved) {
        return NextResponse.redirect(new URL("/pending", req.url));
      }
    }

    // 3. Jika user yang sudah disetujui (atau gate sedang nonaktif) mencoba mengakses /pending, arahkan ke home
    if (path === "/pending" && (!isGateActive || isApproved)) {
      return NextResponse.redirect(new URL("/", req.url));
    }
  },
  {
    callbacks: {
      authorized: async ({ token, req }) => {
        const path = req.nextUrl.pathname;

        // Admin wajib login dan memiliki role admin
        if (path.startsWith("/admin")) {
          return !!token && token.role === "admin";
        }

        const isGateActive = await getAuthGateSetting();

        // Jika opsi login full fitur dimatikan, seluruh pengunjung (guest) bebas akses
        if (!isGateActive) {
          return true;
        }

        // Rute VIP yang wajib login saat opsi full fitur aktif (Guest diarahkan ke /login)
        const protectedRoutes = [
          "/signal",
          "/foreign",
          "/backtest",
          "/ownership",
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
    "/foreign/:path*",
    "/backtest/:path*",
    "/ownership/:path*",
    "/group/:path*",
    "/explorer/:path*",
    "/pending",
  ],
};
