# Windows x64 acceptance check

This is an unsigned test candidate built from the public offline demo. A successful automated run opens the extracted EXE on a hosted Windows Server runner. That is not the same as a person testing on a Windows desktop. Do not treat this ZIP as a verified release.

1. On a physical Windows 10/11 x64 PC, compare the ZIP's SHA-256 with the supplied checksum (`Get-FileHash .\YinYangDashboard-windows-x64.zip`). Record the checksum and Windows version.
2. Extract the **whole folder**. Double-click **YinYangDashboard.exe** from inside it. No Python or API key is required. Record any signing or policy warning; do not disable security protections.
3. Confirm the English workspace opens. Click a region on the map and note whether you see the 3D view or the selectable 2D fallback. In **Yang / Past / Upstream**, select **SIM0049.SZ**. Check that the tape, intraday chart and candles render. A 2D pass does not validate 3D.
4. With the gate at **100m**, step from **10:10** to **10:15**. At 99m the stock is Watching; at 104m it is New. Step forward once, then rewind to 10:10: First seen must be blank again.
5. Switch to the Chinese workspace and back. Close the app, reopen it and verify it starts cleanly. Repeat once without network access. Record any blank panels, clipped controls or lingering app processes.

Report the result for this exact ZIP, including display scaling and any failed step. Do not send account details, tokens or private screenshots.
