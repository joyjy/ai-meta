// macOS Foundation bridge. Input is already normalized metadata; no hook bodies.
ObjC.import('Foundation');
const defaultNotificationName = 'com.agent-pulse.state.v1';

function output(value) {
    const data = $(JSON.stringify(value) + '\n').dataUsingEncoding($.NSUTF8StringEncoding);
    $.NSFileHandle.fileHandleWithStandardOutput.writeData(data);
}

function run(argv) {
    const center = $.NSDistributedNotificationCenter.defaultCenter;
    const notificationName = (argv[0] === 'post' ? argv[1] : argv[2]) || defaultNotificationName;
    if (argv[0] === 'post') {
        const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
        const info = $.NSJSONSerialization.JSONObjectWithDataOptionsError(data, 0, Ref());
        center.postNotificationNameObjectUserInfoDeliverImmediately($(notificationName), $('com.agent-pulse.agent-state'), info, true);
        return;
    }
    if (argv[0] !== 'watch') throw new Error('Expected post or watch');
    ObjC.registerSubclass({
        name: 'AIMetaAgentStateObserver',
        methods: {
            'received:': {
                types: ['void', ['id']],
                implementation: function (notification) {
                    const event = ObjC.deepUnwrap(notification.userInfo);
                    output({kind: 'event', event: event});
                }
            }
        }
    });
    const observer = $.AIMetaAgentStateObserver.alloc.init;
    center.addObserverSelectorNameObjectSuspensionBehavior(observer, 'received:', $(notificationName), $(), 4);
    output({kind: 'ready', notification: notificationName});
    const seconds = Number(argv[1]);
    const deadline = seconds > 0 ? Date.now() + seconds * 1000 : Infinity;
    try {
        while (Date.now() < deadline) {
            $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.1));
        }
    } finally {
        center.removeObserver(observer);
    }
}
