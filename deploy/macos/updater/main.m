/*
 * The update agent for the macOS client.
 *
 * Sparkle updates the *application bundle*, and the client's application is a
 * launcher that execs a Python daemon — it has no run loop and cannot host an
 * updater. So Sparkle lives here, in a tiny accessory app inside the bundle,
 * and is told to update its host by path rather than itself (D141).
 *
 * It runs from a LaunchAgent once a day and exits when the check is over: with
 * no update immediately, with one after the person answers Sparkle's alert.
 * Sparkle's own scheduler is not used because launchd is the schedule.
 *
 * The person's choice is Sparkle's to remember (its settings live on the host
 * bundle, so they survive this helper). If they decline automatic checks,
 * `checkForUpdatesInBackground` does nothing and this exits — consent is not
 * something a daily timer gets to overrule.
 */

#import <Cocoa/Cocoa.h>
#import <Sparkle/Sparkle.h>

@interface NeumanUpdater : NSObject <SPUUpdaterDelegate>
@end

@implementation NeumanUpdater

- (void)updater:(SPUUpdater *)updater didFindValidUpdate:(SUAppcastItem *)item
{
    NSLog(@"neuman-updater: %@ is available", item.displayVersionString);
}

- (void)updater:(SPUUpdater *)updater didAbortWithError:(NSError *)error
{
    NSLog(@"neuman-updater: %@", error.localizedDescription);
    [NSApp terminate:nil];
}

- (void)updater:(SPUUpdater *)updater
    didFinishUpdateCycleForUpdateCheck:(SPUUpdateCheck)updateCheck
    error:(NSError *)error
{
    // The cycle ends when the check has finished and any alert has been
    // answered, so this is the one place the agent may exit. Sparkle
    // terminates the process itself when the person chooses Install.
    if (error != nil) {
        NSLog(@"neuman-updater: %@", error.localizedDescription);
    }
    [NSApp terminate:nil];
}

@end

int main(int argc, const char *argv[])
{
    @autoreleasepool {
        NSString *hostPath = @"/Applications/Neuman.app";
        if (argc > 1) {
            hostPath = [NSString stringWithUTF8String:argv[1]];
        }
        NSBundle *host = [NSBundle bundleWithPath:hostPath];
        if (host == nil || ![host.bundleIdentifier isEqualToString:@"dev.neuman.client"]) {
            fprintf(stderr, "neuman-updater: no Neuman.app at %s\n", hostPath.UTF8String);
            return 2;
        }

        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];

        NeumanUpdater *delegate = [[NeumanUpdater alloc] init];
        SPUStandardUserDriver *driver =
            [[SPUStandardUserDriver alloc] initWithHostBundle:host delegate:nil];
        SPUUpdater *updater =
            [[SPUUpdater alloc] initWithHostBundle:host
                                 applicationBundle:[NSBundle mainBundle]
                                        userDriver:driver
                                          delegate:delegate];

        NSError *error = nil;
        if (![updater startUpdater:&error]) {
            fprintf(
                stderr, "neuman-updater: %s\n",
                error.localizedDescription.UTF8String ?: "could not start"
            );
            return 1;
        }
        [updater checkForUpdatesInBackground];
        [NSApp run];
    }
    return 0;
}
