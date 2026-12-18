# Industrial UI virtual desktop evidence

Generated from the actual `MainWindow` using Qt `QWidget.grab()` while running the seeded `Scenario.IMPACT` recording (`seed=42`, simulated). The dataset workspace view used the existing synthetic REQ-IMU-030 demo workspace read-only; its source files and dataset versions were not modified.

Desktop: Xfce/X11, 1364×1024 physical desktop. The window manager clamped the requested 1366×768 window to 1180×812 for the first five workspace captures. These filenames denote the requested test case, not the captured pixel size. The 1280×720 and 1920×1080 Qt widget captures have the exact requested pixel dimensions; these are widget renders resized in the live Qt session, not separate physical-monitor validations.

Captured pages: realtime, history, analysis, events, dataset annotation. The requested 1366×768 outer-window layout still needs a repeatable desktop window-manager configuration and fresh screenshot after latest plot-canvas styling. Desktop mouse/keyboard interaction evidence is also pending because terminal input focus could not be acquired in this session. Offscreen Qt tests are not represented as physical desktop evidence.
