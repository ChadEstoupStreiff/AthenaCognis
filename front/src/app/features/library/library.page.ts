import { ChangeDetectionStrategy, Component } from '@angular/core';
import { FileSearchBrowserComponent } from '../../shared/search/file-search-browser.component';

/** Library: search every file with filters, browse results, act on a selection. */
@Component({
  selector: 'ac-library-page',
  imports: [FileSearchBrowserComponent],
  templateUrl: './library.page.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LibraryPage {}
