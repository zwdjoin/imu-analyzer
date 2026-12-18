# Industrial UI virtual desktop evidence

Generated from the actual `MainWindow` using Qt `QWidget.grab()` while running the seeded `Scenario.IMPACT` recording (`seed=42`, simulated). The dataset workspace view used the existing synthetic REQ-IMU-030 demo workspace read-only; its source files and dataset versions were not modified.

Desktop: Xfce/X11, 1364×1024 physical desktop. The window manager clamped the requested 1366×768 window to 1180×812 for the first five workspace captures. These filenames denote the requested test case, not the captured pixel size. The 1280×720 and 1920×1080 Qt widget captures have the exact requested pixel dimensions; these are widget renders resized in the live Qt session, not separate physical-monitor validations.

Captured pages: realtime, history, analysis, events, dataset annotation. The current 1366×768 case is constrained to 1180×812 by the active Xfce window manager; it shows compact navigation with the inspector folded. Fresh Qt/X11 screenshots were captured after applying the dark plot theme, 1280 px compact breakpoint, value wrapping, and corrected GYRO axis label. The 1280×720 and 1920×1080 files are exact-size live Qt widget grabs; the X11 desktop itself remained 1364×1024, so they do not represent physical-screen validation at those monitor modes.

Direct desktop input was also exercised on the actual application window: generated a simulated sample, navigated to history and analysis, and dragged the ACC range selection. The displayed Peak/RMS coverage changed from 1000 samples to 887 samples. Mouse wheel zoom was not conclusively verified. No physical hardware was connected or operated.
