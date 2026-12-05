package online.mrmsystem.towems;

/**
 * The origin a page must be on before the shell lets it drive the bridge.
 *
 * <p>Compared by parsed host rather than by string prefix, so
 * {@code project-towems.online.evil} is never treated as the TOWEMS origin.
 * Kept free of Android imports so it can be checked by a plain JVM unit test.
 */
final class TowemsOrigin {

    /** Production scheme the WebView must be on. */
    static final String SCHEME = "https";

    /** Production host the WebView must be on. */
    static final String HOST = "project-towems.online";

    private TowemsOrigin() {}

    static boolean accepts(String scheme, String host) {
        return SCHEME.equals(scheme) && HOST.equals(host);
    }
}
