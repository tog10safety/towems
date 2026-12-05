package online.mrmsystem.towems;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class TowemsOriginTest {

    @Test
    public void the_production_host_is_accepted_over_https() {
        assertTrue(TowemsOrigin.accepts("https", "project-towems.online"));
    }

    @Test
    public void other_origins_are_rejected() {
        // The lapsed registration now belongs to someone else.
        assertFalse(TowemsOrigin.accepts("https", "mrm-system.online"));
        // A host that merely starts with the production host.
        assertFalse(TowemsOrigin.accepts("https", "project-towems.online.evil"));
        // A downgraded transport on the right host.
        assertFalse(TowemsOrigin.accepts("http", "project-towems.online"));
        // No page loaded yet.
        assertFalse(TowemsOrigin.accepts(null, null));
    }
}
