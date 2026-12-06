/**
 * Icons for the app, in the style of the landing page's product demo: line
 * icons on a 16-unit grid that take `currentColor`, plus the aiAdaptiv mark
 * and the two sign-in provider marks. All are decorative (aria-hidden); the
 * element that holds one carries the accessible name.
 */
import type { ReactNode } from "react";

type IconProps = { className?: string };

/** The aiAdaptiv logo mark (from the landing page), filled with currentColor. */
export function BrandMark({ className }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 704 720" aria-hidden="true" focusable="false">
      <path
        fill="currentColor"
        d="M91.107361,682.980957 C52.792820,660.016541 31.683256,626.191345 25.633656,582.673767 C21.615532,553.769470 28.492750,526.981873 41.334896,501.158539 C78.647636,426.128998 115.593552,350.917145 152.779694,275.824463 C181.020630,218.795486 209.430008,161.849930 237.724625,104.847504 C257.487061,65.034058 288.731781,39.632984 332.358154,30.437542 C392.954437,17.665237 453.953430,48.267132 481.252808,103.899506 C513.100464,168.800781 545.564392,233.399292 577.566162,298.225342 C612.446289,368.882263 647.591187,439.415192 681.681641,510.452789 C703.580566,556.085510 699.525391,600.569275 671.081177,642.610657 C654.548767,667.045898 633.373596,686.065613 604.751099,694.630981 C562.367615,707.314331 521.458191,704.347168 483.714294,679.251831 C469.083252,669.523926 457.561005,656.576416 447.912140,641.997070 C434.753479,622.114563 418.104614,606.433594 394.962616,599.174744 C351.061951,585.404724 301.786285,596.001099 273.850372,638.909302 C252.129639,672.271240 221.741409,692.468750 182.704742,699.824768 C150.143875,705.960510 119.900169,699.403809 91.107361,682.980957 M463.476349,200.846832 C450.030792,237.406708 410.799469,264.684723 370.169495,266.290955 C352.838776,266.976105 336.115265,263.084076 319.166718,260.888367 C297.712433,258.108978 276.347687,255.230591 254.575958,257.112000 C213.653763,260.648254 183.064377,279.335083 164.746628,316.755707 C136.769073,373.910004 108.746414,431.042206 80.778236,488.201111 C80.109108,489.568604 78.662277,490.914948 79.835114,492.727936 C81.456245,492.930420 82.329407,491.792542 83.273003,490.915131 C107.523766,468.365143 137.278946,459.279602 169.322800,456.893860 C195.197739,454.967346 220.831406,457.920288 246.012039,464.353699 C332.591217,486.473907 401.787323,534.813721 456.880249,604.332764 C464.741211,614.252075 471.745483,624.858826 479.749908,634.654114 C500.221039,659.705383 527.423096,671.614624 559.225647,672.442200 C579.241455,672.963074 597.855347,666.724976 615.162048,656.436035 C656.384338,631.929382 675.874146,577.322021 659.096924,532.344116 C652.329651,514.202087 643.086914,497.182129 634.543457,479.871094 C581.168152,371.719818 527.581543,263.672852 474.047302,155.600037 C473.394073,154.281326 473.002441,152.678314 471.079987,151.626511 C471.966858,168.659042 470.007111,184.732208 463.476349,200.846832 z"
      />
    </svg>
  );
}

/**
 * One-colour provider marks. Google is from Simple Icons (CC0); the Microsoft
 * mark is drawn from four plain squares. Unknown providers render nothing.
 */
export function ProviderIcon({ name, className }: { name: string; className?: string }) {
  if (name !== "microsoft" && name !== "google") return null;
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">
      {name === "microsoft" ? (
        <>
          <rect x="1" y="1" width="10.4" height="10.4" />
          <rect x="12.6" y="1" width="10.4" height="10.4" />
          <rect x="1" y="12.6" width="10.4" height="10.4" />
          <rect x="12.6" y="12.6" width="10.4" height="10.4" />
        </>
      ) : (
        <path d="M12.48 10.92v3.28h7.84c-.24 1.84-.853 3.187-1.787 4.133-1.147 1.147-2.933 2.4-6.053 2.4-4.827 0-8.6-3.893-8.6-8.72s3.773-8.72 8.6-8.72c2.6 0 4.507 1.027 5.907 2.347l2.307-2.307C18.747 1.44 16.133 0 12.48 0 5.867 0 .307 5.387.307 12s5.56 12 12.173 12c3.573 0 6.267-1.173 8.373-3.36 2.16-2.16 2.84-5.213 2.84-7.667 0-.76-.053-1.467-.173-2.053H12.48z" />
      )}
    </svg>
  );
}

function line(path: ReactNode, viewBox = "0 0 16 16") {
  return function Icon({ className }: IconProps) {
    return (
      <svg
        className={className}
        viewBox={viewBox}
        fill="none"
        stroke="currentColor"
        strokeWidth={1.4}
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        focusable="false"
      >
        {path}
      </svg>
    );
  };
}

export const ChatIcon = line(<path d="M4 5.5h12v8H9l-3.5 3v-3H4z" />, "0 0 20 20");
export const DocsIcon = line(<path d="M6 3.5h8v13H6zM8.5 7h3M8.5 10h3" />, "0 0 20 20");
export const LogIcon = line(<path d="M5 5h10M5 10h10M5 15h6" />, "0 0 20 20");
export const ShieldIcon = line(<path d="M10 3l6 2.2v4.3c0 3.6-2.5 6.1-6 7.5-3.5-1.4-6-3.9-6-7.5V5.2zM7.5 10l1.8 1.8L12.8 8" />, "0 0 20 20");
export const GearIcon = line(
  <>
    <circle cx="10" cy="10" r="2.4" />
    <path d="M10 3v2M10 15v2M3 10h2M15 10h2M5 5l1.4 1.4M13.6 13.6L15 15M5 15l1.4-1.4M13.6 6.4L15 5" />
  </>,
  "0 0 20 20",
);
export const HandshakeIcon = line(<path d="M3 8l3-3 4 2 4-2 3 3-7 7zM7 10l2 2M9 8.5l2.5 2.5" />, "0 0 20 20");
export const SignOutIcon = line(<path d="M8 4H4.5v12H8M12 6.5L15.5 10 12 13.5M15.5 10H8" />, "0 0 20 20");

export const LockIcon = line(
  <>
    <rect x="3.5" y="7" width="9" height="6.5" rx="1.5" />
    <path d="M5.5 7V5.2a2.5 2.5 0 0 1 5 0V7" />
  </>,
);
export const NoteIcon = line(<path d="M4.5 2.5h5l2.5 2.5v8.5h-7.5zM9.5 2.5V5H12M6.5 8h3.5M6.5 10.5h3.5" />);
export const RouteIcon = line(
  <>
    <circle cx="3.5" cy="8" r="1.5" />
    <circle cx="12.5" cy="4" r="1.5" />
    <circle cx="12.5" cy="12" r="1.5" />
    <path d="M5 8h2.5c1.5 0 1.5-4 3.5-4M7.5 8c1.5 0 1.5 4 3.5 4" />
  </>,
);
export const MaskIcon = line(<path d="M2.5 6.5c2-1.5 9-1.5 11 0 0 3-2 5-5.5 5S2.5 9.5 2.5 6.5zM5.5 8h1M9.5 8h1" />);
export const SendIcon = line(<path d="M8 13V3M3.5 7.5L8 3l4.5 4.5" />);
