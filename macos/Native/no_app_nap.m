// OpenGame per-process App Nap suppression library (MIT License).
// Compiled as a universal (x86_64 + arm64) dynamic library and injected into
// Wine game processes when OPENGAME_DISABLE_APP_NAP=1 is set so macOS
// runningboardd does not throttle active game sessions into App Nap.

#import <Foundation/Foundation.h>
#include <stdlib.h>
#include <string.h>

static id g_opengame_activity = nil;

__attribute__((constructor))
static void opengame_prevent_app_nap(void) {
    const char *flag = getenv("OPENGAME_DISABLE_APP_NAP");
    if (!flag || strcmp(flag, "1") != 0) {
        return;
    }
    @autoreleasepool {
        NSActivityOptions opts =
            NSActivityUserInitiatedAllowingIdleSystemSleep |
            NSActivityLatencyCritical;
        g_opengame_activity = [[NSProcessInfo processInfo]
            beginActivityWithOptions:opts
                              reason:@"OpenGame active Windows game session"];
    }
}
